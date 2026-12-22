const KEY = "wedsnap_theme";

export function getTheme() {
  if (typeof window === "undefined") return "light";
  try {
    const v = localStorage.getItem(KEY);
    return v === "dark" || v === "system" || v === "light" ? v : "light";
  } catch {
    return "light";
  }
}

export function applyTheme(mode) {
  if (typeof window === "undefined") return;
  const dark =
    mode === "dark" ||
    (mode === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
}

export function setTheme(mode) {
  try {
    localStorage.setItem(KEY, mode);
  } catch {}
  applyTheme(mode);
}
