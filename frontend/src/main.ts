import "./style.css";
import { getConfig, postCapture } from "./api";
import { clear, el } from "./ui";
import type { AppConfig } from "./types";

const root = document.getElementById("app")!;
let config: AppConfig;

async function boot(): Promise<void> {
  config = await getConfig();
  renderPickProperty();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
}

function renderPickProperty(): void {
  clear(root);
  root.append(el("h1", { textContent: "Which property?" }));
  for (const p of config.properties) {
    root.append(el("button", {
      className: "prop-btn", textContent: p.name,
      onclick: () => renderCapture(p.key),
    }));
  }
}

function renderCapture(property: string): void {
  clear(root);
  const input = el("input", { type: "file", accept: "image/*" });
  input.setAttribute("capture", "environment");  // `capture` is a content attribute, not a typed IDL property
  const preview = el("img", { className: "preview" });
  const useBtn = el("button", { textContent: "Use photo", disabled: true });
  let file: File | null = null;

  input.onchange = () => {
    file = input.files?.[0] ?? null;
    if (file) { preview.src = URL.createObjectURL(file); useBtn.disabled = false; }
  };
  useBtn.onclick = () => { if (file) upload(property, file); };

  root.append(
    el("h1", { textContent: "Take a photo" }),
    input, preview, useBtn,
    el("button", { textContent: "Back", onclick: renderPickProperty }),
  );
}

async function upload(property: string, file: File): Promise<void> {
  clear(root);
  root.append(el("p", { textContent: "Uploading…" }));
  try {
    const res = await postCapture(file, property);
    clear(root);
    root.append(
      el("h1", { textContent: "Saved" }),
      el("p", { textContent: `Photo stored (id ${res.id}).` }),
      el("button", { textContent: "Another", onclick: () => renderCapture(property) }),
    );
  } catch (e) {
    clear(root);
    root.append(
      el("h1", { textContent: "Upload failed" }),
      el("p", { className: "error", textContent: String(e) }),
      el("button", { textContent: "Retry", onclick: () => renderCapture(property) }),
    );
  }
}

boot();
