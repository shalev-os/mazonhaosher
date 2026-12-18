import { useEffect, useState } from "react";
import { Monitor, Moon, Sun } from "lucide-react";
import { APPEARANCE_KEY, DARK_QUERY, applyAppearance, normalizeAppearance, storedAppearance } from "@/appearance";

export default function AppearanceSelect() {
  const [appearance, setAppearance] = useState(storedAppearance);
  const Icon = appearance === "dark" ? Moon : appearance === "system" ? Monitor : Sun;

  useEffect(() => {
    applyAppearance(appearance);
    if (appearance !== "system") return;
    const media = window.matchMedia(DARK_QUERY);
    const refresh = () => applyAppearance(appearance);
    media.addEventListener("change", refresh);
    return () => media.removeEventListener("change", refresh);
  }, [appearance]);

  useEffect(() => {
    const refresh = (event: StorageEvent) => {
      if (event.key === APPEARANCE_KEY || event.key === null) setAppearance(storedAppearance());
    };
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, []);

  return (
    <label className="atelier-appearance" title="מצב תצוגה">
      <Icon size={20} aria-hidden="true" />
      <select aria-label="מצב תצוגה" value={appearance} onChange={(event) => {
        const next = normalizeAppearance(event.currentTarget.value);
        setAppearance(next);
        try {
          window.localStorage.setItem(APPEARANCE_KEY, next);
        } catch {
          // Selection still applies to this page without storage.
        }
      }}>
        <option value="light">בהיר</option>
        <option value="dark">כהה</option>
        <option value="system">לפי המכשיר</option>
      </select>
    </label>
  );
}
