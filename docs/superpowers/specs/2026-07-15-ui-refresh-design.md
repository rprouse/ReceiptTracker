# UI Refresh — mobile styling, app bar, theme toggle

**Date:** 2026-07-15
**Status:** Design approved, pending plan

## Goal

Make the capture PWA look and feel more like a mobile application without
disturbing its behavior. Three user-facing outcomes:

1. Adopt a CSS framework so the app reads as a polished mobile UI.
2. Add a persistent app title.
3. Add a manual light/dark theme toggle (today the app silently follows the OS).

This is a **presentational change plus one new module**. No backend, no API, no
change to the capture → submit flow, and nothing that blocks Stage 3.

## Context

The frontend is vanilla TypeScript with a tiny `el()` DOM helper (`ui.ts`) that
imperatively builds four screens from `main.ts`: pick property → capture photo →
receipt-details form → done. Styling is ~7 lines of CSS. `color-scheme: light
dark` is already set, so the app follows the OS theme but offers no manual
control. It is a PWA (manifest + service worker) with a strict `tsc` build gate,
and the codebase deliberately favors small, focused, dependency-light units.

## Decisions

- **Framework: Pico.css (classless).** Styles semantic HTML automatically, so
  the existing `el()`-emitted `<button>`/`<input>`/`<select>`/`<label>` markup is
  styled with no per-element class churn. ~10KB, mobile-friendly, and its
  `data-theme` attribute makes the toggle nearly free.
- **Delivery: npm dependency bundled by Vite** (`@picocss/pico`), not a CDN. Keeps
  the app fully self-contained so it works offline and behind Tailscale, and the
  service worker caches it as part of the app shell. A CDN would break offline use
  and the self-contained principle.
- **Toggle: two-state, remembered.** A single control flips Light ↔ Dark and
  persists the choice in `localStorage`. On first visit (no stored value) it
  defaults to the OS preference; thereafter it sticks to the last choice.
- **Header: persistent app bar.** A fixed top bar shows "Receipt Tracker" with the
  theme toggle on the right, present on every screen. Existing per-screen headings
  stay as section titles below it.

## Design

### 1. Dependency & delivery

Add `@picocss/pico` to `frontend/package.json`. Import it once at the top of
`main.ts`, before `./style.css`. Vite bundles it into the built CSS, keeping the
app offline-safe and SW-cached. `style.css` shrinks to a handful of
app-specific overrides only (error text, image-preview sizing, property-button
grouping) — everything Pico already covers is removed.

### 2. Persistent app bar (title + toggle)

Restructure `index.html` so the body is a persistent `<header>` above
`<main id="app">`:

- `<header>` holds **"Receipt Tracker"** (left) and a theme-toggle button (right),
  styled as a Pico nav bar, present on every screen.
- The app bar lives **outside** `#app`. `clear(root)` only wipes `#app`, so the
  bar is rendered once at boot and is never touched by screen transitions.
- The existing per-screen `<h1>`s ("Take a photo", "Receipt details", …) stay and
  now read as section titles beneath the bar.

### 3. Theme toggle — new `theme.ts` module

A small focused unit consistent with the one-module-one-job convention:

- **Resolve:** pure function `resolveTheme(stored, systemPrefersDark) → "light" |
  "dark"` — returns the stored choice if present, else the OS preference.
  Unit-testable without the DOM.
- **Apply:** set `data-theme` on `<html>` (Pico reads this) and keep
  `<meta name="theme-color">` in sync so the mobile status bar matches the theme.
- **Toggle:** flip current → opposite, persist to `localStorage["theme"]`,
  re-apply.
- The toggle button shows a sun/moon glyph with an `aria-label`, wired up in
  `boot()` in `main.ts`.

### 4. Scope boundary — what stays the same

The capture → form → done state machine, the `el()`/`clear()` helpers, `api.ts`,
`form.ts`, the two-request receipt flow, and the service worker's `/api`
exclusion are all untouched.

### 5. Testing

- New `theme.test.ts`: covers `resolveTheme` (stored value wins over system;
  system fallback in both directions) and that toggling persists the new value and
  flips `data-theme`.
- Existing `api.test.ts` / `form.test.ts` are unaffected.
- `npm run build` (strict `tsc`) remains the type gate; Pico is CSS-only and adds
  no type surface.

## Non-goals

- No changes to backend, API, or the receipt flow.
- No Stage 3 (VLM) work.
- No three-state (System/Light/Dark) theme control — deliberately deferred as
  YAGNI.
- No component/JS UI framework (Framework7/Onsen/etc.) — overkill for four screens.
