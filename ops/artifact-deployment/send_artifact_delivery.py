#!/usr/bin/env python3
"""Trusted main-branch Actions job: deliver only short-lived, signed artifact URLs."""
from contextlib import contextmanager
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request


# Protocol equivalent to shalev-os/oshercc's artifact-only notifier.
REPO = "shalev-os/mazonhaosher"
DEST = "https://mazonhaosher.co.il/_ops/deploy"
WORKFLOW = "deploy.yml"
SOURCE_WORKFLOW = "Validate static site"
API = "https://api.github.com"
LIMIT = 100 * 1024 * 1024
SHA = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"sha256:([a-f0-9]{64})")

class ReleaseError(Exception):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = urllib.request.build_opener(NoRedirect())

def api(path, token=None):
    if not re.fullmatch(r"/repos/[A-Za-z0-9_./?=&-]+", path):
        raise ReleaseError("Invalid GitHub API path")
    req = urllib.request.Request(API + path, headers={
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "osher-artifact-stager",
    })
    if token is not None:
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    return OPENER.open(req, timeout=12)

def object_at(path, token=None):
    with api(path, token) as res:
        body = res.read(4 * 1024 * 1024 + 1)
    if len(body) > 4 * 1024 * 1024:
        raise ReleaseError("GitHub metadata was too large")
    value = json.loads(body)
    if not isinstance(value, dict):
        raise ReleaseError("Unexpected GitHub metadata")
    return value

def main_sha(repo, token=None):
    value = object_at(f"/repos/{repo}/git/ref/heads/main", token)
    sha = (value.get("object") or {}).get("sha", "")
    if value.get("ref") != "refs/heads/main" or not SHA.fullmatch(sha):
        raise ReleaseError("No verified main revision")
    return sha

def pick_run(data, sha, repo, requested=None):
    for item in data.get("workflow_runs", []):
        if (item.get("head_sha") == sha and item.get("head_branch") == "main"
            and item.get("event") in ("push", "workflow_dispatch")
            and (item.get("head_repository") or {}).get("full_name") == repo
            and item.get("status") == "completed" and item.get("conclusion") == "success"
            and type(item.get("id")) is int and item["id"] > 0
            and (requested is None or item["id"] == requested)
            and type(item.get("run_attempt")) is int and item["run_attempt"] > 0):
            return item
    return None

def pick_artifact(data, name):
    rows = [item for item in data.get("artifacts", []) if item.get("name") == name and item.get("expired") is False]
    if len(rows) != 1:
        raise ReleaseError("Expected a single current artifact")
    item = rows[0]
    digest = DIGEST.fullmatch(item.get("digest") or "")
    size = item.get("size_in_bytes")
    if not digest or type(item.get("id")) is not int or item["id"] <= 0 or type(size) is not int or not 0 < size <= LIMIT + 65536:
        raise ReleaseError("Invalid artifact digest or size")
    return item["id"], digest.group(1), size

STORAGE_HOST = re.compile(r"productionresultssa[0-9a-z]{1,28}\.blob\.core\.windows\.net")

def check_storage_url(url):
    if not isinstance(url, str) or len(url) > 3072 or any(ord(c) < 33 for c in url):
        raise ReleaseError("Invalid artifact storage URL")
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or not STORAGE_HOST.fullmatch(parsed.hostname or "")
        or parsed.username or parsed.password or parsed.port not in (None, 443)
        or parsed.fragment or not parsed.path.startswith("/") or not parsed.query):
        raise ReleaseError("Unrecognized GitHub artifact storage")
    return url


@contextmanager
def http_phase(label):
    try:
        yield
    except urllib.error.HTTPError as e:
        # Permit only fixed categories and a validated correlation ID in logs.
        # Never emit raw headers, URLs, response bodies, or credentials.
        if label == "Osher receiver":
            challenge = e.headers.get("CF-Mitigated", "").lower() == "challenge"
            ray = e.headers.get("CF-Ray", "")
            if re.fullmatch(r"[0-9a-f]{12,32}-[A-Z]{3}", ray):
                print(f"Cloudflare correlation ID: {ray}", file=sys.stderr)
            if challenge:
                print("Cloudflare explicitly returned a challenge.", file=sys.stderr)
        raise SystemExit(f"Artifact delivery failed at {label} (HTTP {e.code}).") from None

def signed_url(repo, artifact_id, credential):
    try:
        with api(f"/repos/{repo}/actions/artifacts/{artifact_id}/zip", credential):
            raise ValueError("Unexpected direct response")
    except urllib.error.HTTPError as e:
        if e.code != 302:
            raise
        url = e.headers.get("Location", "")
        e.close()
    return check_storage_url(url)

def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    if repo != REPO or os.environ["BUILD_WORKFLOW"] != SOURCE_WORKFLOW:
        raise ReleaseError("Unexpected delivery source")
    credential = os.environ["GH_ARTIFACT_READ_TOKEN"]
    requested = int(os.environ["BUILD_RUN_ID"])
    with http_phase("GitHub build lookup"):
        sha = main_sha(repo, credential)
        run = pick_run(object_at(f"/repos/{repo}/actions/workflows/{WORKFLOW}/runs?branch=main&head_sha={sha}&per_page=20",
                                 credential), sha, repo)
    if not run or run["id"] != requested:
        print("The triggering build is no longer the successful build for main. Nothing sent.")
        return
    with http_phase("GitHub artifact listing"):
        packed = object_at(f"/repos/{repo}/actions/runs/{requested}/artifacts?per_page=100", credential)
    headers = {"X-Osher-Run": str(requested), "X-Osher-Commit": sha}
    # Mint OIDC first so artifact links are only minted once the request is ready to send.
    oidc_uri = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&" + urllib.parse.urlencode({"audience": DEST})
    oidc_req = urllib.request.Request(oidc_uri, headers={
        "Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"],
    })
    with http_phase("GitHub OIDC"), OPENER.open(oidc_req, timeout=8) as f:
        oidc = json.load(f)["value"]
    aid, _, _ = pick_artifact(packed, f"site-{sha}-{run['run_attempt']}")
    headers["X-Osher-Site-Id"] = str(aid)
    with http_phase("GitHub signed URL"):
        headers["X-Osher-Site-Url"] = signed_url(repo, aid, credential)
    # Block redirects; do not send signed URLs or OIDC to any other origin.
    headers["User-Agent"] = "Osher-Artifact-Delivery/1.0"
    req = urllib.request.Request(DEST, headers=headers, data=b"", method="POST")
    req.add_unredirected_header("Authorization", "Bearer " + oidc)
    with http_phase("Osher receiver"), OPENER.open(req, timeout=15) as f:
        if f.status != 202:
            raise ValueError("Delivery not accepted")
    print("GitHub artifact delivery accepted by deployment receiver.")

if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        sys.exit(f"Artifact delivery failed (HTTP {e.code}).")
    except Exception:
        # Never print a signed URL, bearer credential, or upstream request details.
        sys.exit("Artifact delivery failed; previous release remains available.")
