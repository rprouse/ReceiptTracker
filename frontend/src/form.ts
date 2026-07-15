import type { SubmitPayload } from "./types";

export function todayInEdmonton(now: Date = new Date()): string {
  // en-CA yields YYYY-MM-DD; timeZone pins it to Mountain regardless of device tz.
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Edmonton", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(now);
}

interface FormInput {
  id: string; property: string; date: string;
  amount: string; category: string; description: string;
}

export type ValidateResult =
  | { ok: true; payload: SubmitPayload }
  | { ok: false; message: string };

export function validateForm(f: FormInput): ValidateResult {
  const description = f.description.trim();
  if (!description) return { ok: false, message: "Description is required." };
  if (!f.category) return { ok: false, message: "Pick a category." };
  const amount = Number(f.amount);
  if (!Number.isFinite(amount) || amount <= 0)
    return { ok: false, message: "Amount must be a positive number." };
  if (!f.date) return { ok: false, message: "Date is required." };
  return { ok: true, payload: {
    id: f.id, property: f.property, date: f.date,
    amount: Math.round(amount * 100) / 100, category: f.category, description,
  } };
}
