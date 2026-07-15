export type Theme = "light" | "dark";

/** Stored choice wins when valid; otherwise follow the OS preference. */
export function resolveTheme(stored: string | null, systemPrefersDark: boolean): Theme {
  if (stored === "light" || stored === "dark") return stored;
  return systemPrefersDark ? "dark" : "light";
}

export function nextTheme(current: Theme): Theme {
  return current === "dark" ? "light" : "dark";
}

const STORAGE_KEY = "theme";

const THEME_COLORS: Record<Theme, string> = {
  light: "#ffffff",
  dark: "#1f2937",
};

function applyTheme(theme: Theme): void {
  document.documentElement.setAttribute("data-theme", theme);
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", THEME_COLORS[theme]);
}

// Show the icon for the action the click performs (moon = "switch to dark").
function iconFor(theme: Theme): string {
  return theme === "dark" ? "☀️" : "🌙";
}

/** Apply the initial theme and wire the toggle button to flip + persist it. */
export function setupTheme(button: HTMLButtonElement): void {
  const systemPrefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  let theme = resolveTheme(localStorage.getItem(STORAGE_KEY), systemPrefersDark);
  const render = (): void => {
    applyTheme(theme);
    button.textContent = iconFor(theme);
    button.setAttribute("aria-pressed", String(theme === "dark"));
  };
  render();
  button.onclick = () => {
    theme = nextTheme(theme);
    localStorage.setItem(STORAGE_KEY, theme);
    render();
  };
}
