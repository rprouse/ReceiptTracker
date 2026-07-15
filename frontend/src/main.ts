import "@picocss/pico/css/pico.classless.min.css";
import "./style.css";
import { getConfig, postCapture, postSubmit } from "./api";
import { clear, el } from "./ui";
import type { AppConfig, ReceiptFields } from "./types";
import { validateForm, todayInEdmonton } from "./form";
import { setupTheme } from "./theme";

const root = document.getElementById("app")!;
let config: AppConfig;

async function boot(): Promise<void> {
  const toggle = document.getElementById("theme-toggle");
  if (toggle instanceof HTMLButtonElement) setupTheme(toggle);
  config = await getConfig();
  renderPickProperty();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
}

function renderPickProperty(): void {
  clear(root);
  root.append(el("h1", { textContent: "Which property?" }));
  for (const p of config.properties) {
    root.append(el("button", {
      textContent: p.name,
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
  root.append(el("p", { textContent: "Reading receipt…" }));
  try {
    const res = await postCapture(file, property);
    renderForm(property, res.id, res.fields);
  } catch (e) {
    clear(root);
    root.append(
      el("h1", { textContent: "Upload failed" }),
      el("p", { className: "error", textContent: String(e) }),
      el("button", { textContent: "Retry", onclick: () => renderCapture(property) }),
    );
  }
}

function labeled(text: string, control: HTMLElement): HTMLElement {
  return el("label", {}, el("span", { textContent: text }), control);
}

function renderForm(property: string, id: string, fields: ReceiptFields): void {
  clear(root);
  const date = el("input", { type: "date", value: fields.date ?? todayInEdmonton() });
  const amount = el("input", { type: "number", inputMode: "decimal", step: "0.01",
    placeholder: "Amount", value: fields.amount != null ? String(fields.amount) : "" });
  const category = el("select");
  category.append(el("option", { value: "", textContent: "Select category…" }));
  for (const c of config.categories)
    category.append(el("option", { value: c, textContent: c, selected: c === fields.category }));
  const description = el("input", { type: "text", placeholder: "Description",
    value: fields.description ?? "" });
  const msg = el("p", { className: "error" });
  const submitBtn = el("button", { textContent: "Save receipt" });

  submitBtn.onclick = async () => {
    const check = validateForm({ id, property, date: date.value, amount: amount.value,
      category: category.value, description: description.value });
    if (!check.ok) { msg.textContent = check.message; return; }
    submitBtn.disabled = true;                 // double-submit guard
    msg.textContent = "";
    try {
      const res = await postSubmit(check.payload);
      renderDone(property, res.filename);
    } catch (e) {
      msg.textContent = `${e}. Your entry is safe — press Save to retry.`;
      submitBtn.disabled = false;              // retry reuses the pending photo server-side
    }
  };

  root.append(el("h1", { textContent: "Receipt details" }),
    labeled("Date", date), labeled("Amount (CAD)", amount),
    labeled("Category", category), labeled("Description", description),
    msg, submitBtn);
}

function renderDone(property: string, filename: string): void {
  clear(root);
  root.append(el("h1", { textContent: "Saved ✓" }),
    el("p", { textContent: `Recorded ${filename}.` }),
    el("button", { textContent: "Add another", onclick: () => renderCapture(property) }));
}

boot();
