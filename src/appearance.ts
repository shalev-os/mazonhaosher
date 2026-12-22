export type Appearance = "light" | "dark" | "system";
export const APPEARANCE_KEY = "mazonhaosher-appearance-v1";
export const DARK_QUERY = "(prefers-color-scheme: dark)";

export function normalizeAppearance(value: unknown): Appearance {
  return value === "dark" || value === "light" ? value : "system";
}

export function resolveAppearance(value: Appearance, systemDark: boolean): "light" | "dark" {
  return value === "dark" || (value === "system" && systemDark) ? "dark" : "light";
}

export function storedAppearance(read = () => window.localStorage.getItem(APPEARANCE_KEY)): Appearance {
  try {
    return normalizeAppearance(read());
  } catch {
    return "system";
  }
}

export function applyAppearance(value: Appearance): void {
  const dark = resolveAppearance(value, window.matchMedia(DARK_QUERY).matches) === "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", dark ? "dark" : "light");
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#24191d" : "#faf6ee");
}
