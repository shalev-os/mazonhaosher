#!/usr/bin/env python3
import contextlib
import io
import json
import os
import urllib.error
import unittest
from unittest.mock import patch

import send_artifact_delivery as sender

SHA = "a" * 40
RUN = 42
ARTIFACT = 73
URL = "https://productionresultssa1.blob.core.windows.net/artifacts/release?sig=ephemeral-test"
ENV = dict(GITHUB_REPOSITORY=sender.REPO, BUILD_RUN_ID=str(RUN),
           BUILD_WORKFLOW=sender.SOURCE_WORKFLOW, GH_ARTIFACT_READ_TOKEN="read-test",
           ACTIONS_ID_TOKEN_REQUEST_URL="https://receiver.example/oidc?request=1",
           ACTIONS_ID_TOKEN_REQUEST_TOKEN="oidc-request-test")
BUILD = dict(head_sha=SHA, head_branch="main", event="push",
             head_repository={"full_name": sender.REPO}, status="completed",
             conclusion="success", id=RUN, run_attempt=2)

def metadata(path, credential):
    if path.endswith("/git/ref/heads/main"):
        return {"ref": "refs/heads/main","object":{"sha":SHA}}
    if "/workflows/" in path:
        return {"workflow_runs":[BUILD]}
    if path.endswith(f"/runs/{RUN}/artifacts?per_page=100"):
        return {"artifacts":[dict(id=ARTIFACT, name=f"site-{SHA}-2",
                                  expired=False, digest="sha256:"+"b"*64, size_in_bytes=100)]}
    raise AssertionError("Unexpected lookup")

class DeliveryTest(unittest.TestCase):
    def test_sends_only_signed_artifact_metadata_and_oidc(self):
        with patch.dict(os.environ, ENV, clear=True), patch.object(sender,"object_at",side_effect=metadata), patch.object(sender,"api") as api, patch.object(sender.OPENER,"open") as opening:
            api.side_effect = urllib.error.HTTPError("https://api.github.com/",302,"",{"Location":URL},None)
            oidc = io.BytesIO(json.dumps({"value":"receiver-oidc-test"}).encode())
            response = io.BytesIO(b"")
            response.status = 202
            opening.side_effect = [oidc, response]
            with contextlib.redirect_stdout(io.StringIO()):
                sender.main()
            req = opening.call_args_list[-1].args[0]
            self.assertEqual(req.full_url,sender.DEST)
            self.assertEqual(req.get_method(),"POST")
            self.assertIsNone(opening.call_args_list[0].args[0].get_header("User-agent"))
            self.assertEqual(dict((k.lower(),v) for k,v in req.header_items()),{
                "authorization":"Bearer receiver-oidc-test","x-osher-run":str(RUN),
                "user-agent":"Osher-Artifact-Delivery/1.0",
                "x-osher-commit":SHA,"x-osher-site-id":str(ARTIFACT),"x-osher-site-url":URL,
            })
            api.assert_called_once_with(f"/repos/{sender.REPO}/actions/artifacts/{ARTIFACT}/zip","read-test")

    def test_rejects_wrong_signed_url(self):
        with patch.object(sender,"api",side_effect=urllib.error.HTTPError("https://api.github.com/",302,"",{"Location":"https://untrusted.example/redirect?sig=x"},None)):
            with self.assertRaises(sender.ReleaseError):
                sender.signed_url(sender.REPO,ARTIFACT,"read-test")

    def test_obsolete_source_never_reaches_oidc_or_receiver(self):
        with patch.dict(os.environ,{**ENV,"BUILD_RUN_ID":"2"},clear=True), patch.object(sender,"object_at",side_effect=metadata), patch.object(sender.OPENER,"open") as opening:
            with contextlib.redirect_stdout(io.StringIO()):
                sender.main()
            opening.assert_not_called()
