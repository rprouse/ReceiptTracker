# UI Refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the capture PWA a mobile-app look with Pico.css, a persistent title bar, and a remembered light/dark toggle — presentational only, no backend or flow changes.

**Architecture:** Add classless Pico.css (npm-bundled by Vite) so the existing semantic markup is styled with no per-element class churn. A persistent `<header>` app bar lives in `index.html` *outside* `#app`, so the `clear(root)` screen transitions never touch it. A new pure-core `theme.ts` module resolves/flips the theme, applies `data-theme` on `<html>` (which Pico reads), and persists the choice.

**Tech Stack:** Vanilla TypeScript + Vite, Pico.css v2 (classless), Vitest (node environment).

## Global Constraints

- Frontend dev commands run from `frontend/`. Type gate: `npm run build` (`tsc` strict + `vite build`). Test: `npm test` (vitest, node env — **no jsdom**).
- `tsconfig.json` is strict with `noUnusedLocals`, `noUnusedParameters`, `noUncheckedIndexedAccess`; `*.test.ts` is excluded from the build type-check.
- Pico is an npm `dependency` bundled by Vite — **never a CDN link** (offline/Tailscale + self-contained principle).
- Theme is **two-state** (light/dark) persisted under `localStorage` key `"theme"`; first-visit default follows the OS via `matchMedia("(prefers-color-scheme: dark)")`.
- `theme.ts` must not touch `document`/`window`/`localStorage` at module top level (tests import it in node env) — only inside functions.
- Do not change `api.ts`, `form.ts`, `ui.ts`, the capture→submit flow, or `sw.js` (`sw.js` must still never cache `/api` or `/health`).
- Commits are signed via 1Password; if a commit fails with "failed to fill whole buffer", it's a signing-agent hiccup — retry the same commit.

---

### Task 1: Pico.css baseline + persistent app bar

Installs Pico, restructures the page into a header + main, and trims `style.css` to app-specific overrides. The toggle button is placed but inert until Task 3. No unit test — the deliverable is verified by the strict build plus a manual look at the dev server.

**Files:**
- Modify: `frontend/package.json` (add `dependencies`)
- Modify: `frontend/index.html` (app-bar markup, header + main structure)
- Modify: `frontend/src/main.ts:1` (import Pico CSS before `style.css`)
- Modify: `frontend/src/style.css` (replace with overrides)

**Interfaces:**
- Consumes: nothing.
- Produces: an `<header>` app bar containing `<button id="theme-toggle" class="theme-toggle">` that Task 3 wires up. `#app` (`<main>`) is unchanged as the screen-render root.

- [ ] **Step 1: Add the Pico dependency**

Edit `frontend/package.json` to add a `dependencies` block (keep the existing `devDependencies`):

```json
  "dependencies": {
    "@picocss/pico": "^2.0.6"
  },
```

Place it directly before `"devDependencies"`.

- [ ] **Step 2: Install it**

Run (from `frontend/`): `npm install`
Expected: `@picocss/pico` appears under `node_modules/@picocss/pico`; `package-lock.json` updates; exit 0.

- [ ] **Step 3: Import Pico before app CSS in `main.ts`**

Change the top of `frontend/src/main.ts` from:

```ts
import "./style.css";
```

to:

```ts
import "@picocss/pico/css/pico.classless.min.css";
import "./style.css";
```

(Pico first so the app-specific `style.css` overrides win.)

- [ ] **Step 4: Restructure `index.html` with the app bar**

Replace the `<body>` of `frontend/index.html` with:

```html
  <body>
    <header>
      <nav>
        <ul><li><strong>Receipt Tracker</strong></li></ul>
        <ul>
          <li>
            <button id="theme-toggle" class="theme-toggle"
              type="button" aria-label="Toggle light and dark theme">🌙</button>
          </li>
        </ul>
      </nav>
    </header>
    <main id="app"></main>
    <script type="module" src="/src/main.ts"></script>
  </body>
```

Leave `<head>` as-is (it already has `<meta name="theme-color" content="#1f2937" />`).

- [ ] **Step 5: Replace `style.css` with Pico overrides**

Replace the entire contents of `frontend/src/style.css` with:

```css
/* App bar: pinned, compact, above the scrolling content. */
body > header {
  position: sticky;
  top: 0;
  z-index: 10;
  margin: 0;
  padding: 0.5rem 1rem;
  background: var(--pico-background-color);
  border-bottom: 1px solid var(--pico-muted-border-color);
}
body > header nav { margin: 0; }

/* Theme toggle: an inline icon button, not a full-width form button. */
.theme-toggle {
  width: auto;
  margin: 0;
  padding: 0.25rem 0.5rem;
  background: transparent;
  border: none;
  font-size: 1.25rem;
  line-height: 1;
}

/* Phone-like single column for the screen content. */
main#app {
  max-width: 32rem;
  margin: 0 auto;
  padding: 1rem;
  display: grid;
  gap: 1rem;
}

img.preview { max-width: 100%; border-radius: var(--pico-border-radius); }
.error { color: #b91c1c; }
```

- [ ] **Step 6: Verify the build passes**

Run (from `frontend/`): `npm run build`
Expected: `tsc` reports no errors and `vite build` writes `dist/` (exit 0). The bundled CSS in `dist/assets/` now contains Pico.

- [ ] **Step 7: Verify existing tests still pass**

Run (from `frontend/`): `npm test`
Expected: `api.test.ts` and `form.test.ts` pass; exit 0.

- [ ] **Step 8: Manual check**

Run (from `frontend/`): `npm run dev`, open the shown URL.
Expected: a top app bar reads "Receipt Tracker" with a 🌙 on the right; the property picker, inputs, and buttons are Pico-styled. Clicking 🌙 does nothing yet (wired in Task 3). Stop the dev server (Ctrl-C) when done.

- [ ] **Step 9: Commit**

```bash
git add frontend/package.json frontend/package-lock.json frontend/index.html frontend/src/main.ts frontend/src/style.css
git commit -m "feat(ui): add Pico.css and persistent app bar"
```

---

### Task 2: Theme logic (pure core, TDD)

The pure, unit-tested heart of the toggle: resolving the initial theme from the stored value and OS preference, and flipping between the two states. No DOM here.

**Files:**
- Create: `frontend/src/theme.ts`
- Test: `frontend/src/theme.test.ts`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `type Theme = "light" | "dark"`
  - `resolveTheme(stored: string | null, systemPrefersDark: boolean): Theme` — stored `"light"`/`"dark"` wins; any other value (incl. `null`) falls back to `systemPrefersDark ? "dark" : "light"`.
  - `nextTheme(current: Theme): Theme` — returns the opposite theme.

- [ ] **Step 1: Write the failing test**

Create `frontend/src/theme.test.ts`:

```ts
import { describe, it, expect } from "vitest";
import { resolveTheme, nextTheme } from "./theme";

describe("resolveTheme", () => {
  it("uses the stored choice when it is valid", () => {
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });
  it("falls back to the system preference when unset", () => {
    expect(resolveTheme(null, true)).toBe("dark");
    expect(resolveTheme(null, false)).toBe("light");
  });
  it("ignores an invalid stored value and uses the system preference", () => {
    expect(resolveTheme("purple", true)).toBe("dark");
    expect(resolveTheme("", false)).toBe("light");
  });
});

describe("nextTheme", () => {
  it("flips between light and dark", () => {
    expect(nextTheme("light")).toBe("dark");
    expect(nextTheme("dark")).toBe("light");
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run (from `frontend/`): `npm test -- theme`
Expected: FAIL — cannot resolve `./theme` (module does not exist yet).

- [ ] **Step 3: Write the minimal implementation**

Create `frontend/src/theme.ts`:

```ts
export type Theme = "light" | "dark";

/** Stored choice wins when valid; otherwise follow the OS preference. */
export function resolveTheme(stored: string | null, systemPrefersDark: boolean): Theme {
  if (stored === "light" || stored === "dark") return stored;
  return systemPrefersDark ? "dark" : "light";
}

export function nextTheme(current: Theme): Theme {
  return current === "dark" ? "light" : "dark";
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run (from `frontend/`): `npm test -- theme`
Expected: PASS (5 assertions across 4 tests); exit 0.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/theme.ts frontend/src/theme.test.ts
git commit -m "feat(ui): add pure theme resolve/flip logic"
```

---

### Task 3: Theme wiring + toggle behavior

Adds the DOM glue to `theme.ts` and calls it from `boot()`, making the app-bar button apply, persist, and flip the theme (and keep the mobile status-bar color in sync). Verified by the build plus a manual toggle-and-reload check — the logic it depends on is already tested in Task 2.

**Files:**
- Modify: `frontend/src/theme.ts` (add `applyTheme`, `setupTheme`, colors, icon)
- Modify: `frontend/src/main.ts` (import and call `setupTheme` in `boot`)

**Interfaces:**
- Consumes: `resolveTheme`, `nextTheme`, `Theme` from Task 2; the `#theme-toggle` button from Task 1.
- Produces: `setupTheme(button: HTMLButtonElement): void` — applies the initial theme, sets the button icon, and wires the click handler.

- [ ] **Step 1: Add the DOM glue to `theme.ts`**

Append to `frontend/src/theme.ts`:

```ts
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
  applyTheme(theme);
  button.textContent = iconFor(theme);
  button.onclick = () => {
    theme = nextTheme(theme);
    localStorage.setItem(STORAGE_KEY, theme);
    applyTheme(theme);
    button.textContent = iconFor(theme);
  };
}
```

- [ ] **Step 2: Call `setupTheme` from `boot()` in `main.ts`**

Add the import alongside the others near the top of `frontend/src/main.ts`:

```ts
import { setupTheme } from "./theme";
```

Then change `boot` from:

```ts
async function boot(): Promise<void> {
  config = await getConfig();
  renderPickProperty();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
}
```

to:

```ts
async function boot(): Promise<void> {
  setupTheme(document.getElementById("theme-toggle") as HTMLButtonElement);
  config = await getConfig();
  renderPickProperty();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
}
```

(`setupTheme` runs before the `await` so the theme applies as early as possible.)

- [ ] **Step 3: Verify the build passes**

Run (from `frontend/`): `npm run build`
Expected: strict `tsc` passes (no unused symbols, no type errors) and `vite build` succeeds; exit 0.

- [ ] **Step 4: Verify all tests pass**

Run (from `frontend/`): `npm test`
Expected: `api`, `form`, and `theme` suites all pass; exit 0.

- [ ] **Step 5: Manual check**

Run (from `frontend/`): `npm run dev`, open the URL.
Expected:
- The bar icon reflects the current theme (🌙 in light, ☀️ in dark).
- Clicking it flips the whole UI between Pico's light and dark palettes and swaps the icon.
- Reload the page: the last-chosen theme persists.
- In DevTools → Application → Local Storage, key `theme` holds `"light"` or `"dark"`.
Stop the dev server when done.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/theme.ts frontend/src/main.ts
git commit -m "feat(ui): wire light/dark theme toggle with persistence"
```

---

## Self-Review

**Spec coverage:**
- Framework = classless Pico.css, npm-bundled → Task 1 (Steps 1–3). ✅
- `style.css` trimmed to overrides → Task 1 (Step 5). ✅
- Persistent app bar with title + toggle, outside `#app` → Task 1 (Step 4). ✅
- Two-state remembered toggle, OS default first visit → Tasks 2 (`resolveTheme`/`nextTheme`) + 3 (`localStorage`, `matchMedia`). ✅
- `data-theme` on `<html>` + `theme-color` meta sync → Task 3 (`applyTheme`). ✅
- Pure, DOM-free testable core → Task 2 tests. ✅
- Scope boundary (api/form/ui/flow/sw untouched) → Global Constraints + no task modifies them. ✅
- Testing: new pure tests, existing unaffected, `npm run build` gate → Tasks 2 & 3 verification steps. ✅

**Placeholder scan:** No TBD/TODO; every code step shows complete code; every command has expected output.

**Type consistency:** `Theme`, `resolveTheme(stored, systemPrefersDark)`, `nextTheme(current)`, and `setupTheme(button)` are used with identical signatures across Tasks 2 and 3 and `main.ts`.

**Note on the spec's test wording:** the spec mentioned testing that "toggling persists + flips `data-theme`". Because vitest runs in the node environment (no jsdom) and the codebase's convention is pure/node tests, the toggle *logic* is unit-tested via the pure `nextTheme`/`resolveTheme` functions (Task 2); the thin `localStorage`/`data-theme` glue is verified by the strict build and the manual check in Task 3, Step 5. This honors the spec's "unit-testable without the DOM" decision without introducing jsdom.
