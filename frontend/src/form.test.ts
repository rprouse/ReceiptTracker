import { describe, it, expect } from "vitest";
import { validateForm } from "./form";

const base = { id: "x", property: "burma-rd", date: "2025-12-14",
  amount: "42.50", category: "Utilities", description: "Gas" };

describe("validateForm", () => {
  it("accepts valid input and parses amount to number", () => {
    const r = validateForm(base);
    expect(r.ok).toBe(true);
    if (r.ok) expect(r.payload.amount).toBe(42.5);
  });
  it("rejects empty description", () => {
    expect(validateForm({ ...base, description: "  " }).ok).toBe(false);
  });
  it("rejects non-positive or non-numeric amount", () => {
    expect(validateForm({ ...base, amount: "0" }).ok).toBe(false);
    expect(validateForm({ ...base, amount: "abc" }).ok).toBe(false);
  });
  it("rejects missing category", () => {
    expect(validateForm({ ...base, category: "" }).ok).toBe(false);
  });
});
