import { describe, it, expect, vi, beforeEach } from "vitest";
import { getConfig, postCapture, postSubmit } from "./api";

beforeEach(() => vi.restoreAllMocks());

describe("api", () => {
  it("getConfig fetches /api/config", async () => {
    const body = { properties: [{ key: "a", name: "A" }], categories: ["X"] };
    vi.stubGlobal("fetch", vi.fn(async () =>
      new Response(JSON.stringify(body), { status: 200 })));
    const cfg = await getConfig();
    expect(cfg.properties[0].name).toBe("A");
  });

  it("postCapture posts multipart and returns the id", async () => {
    const spy = vi.fn(async () =>
      new Response(JSON.stringify({ id: "abc", fields: {
        date: null, amount: null, category: null, description: null } }),
        { status: 200 }));
    vi.stubGlobal("fetch", spy);
    const res = await postCapture(new File(["x"], "r.jpg"), "house-a");
    expect(res.id).toBe("abc");
    const [, init] = spy.mock.calls[0];
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
  });

  it("postCapture throws on non-ok", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("no", { status: 400 })));
    await expect(postCapture(new File(["x"], "r.jpg"), "ghost")).rejects.toThrow();
  });

  it("postSubmit posts JSON and returns result", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      new Response(JSON.stringify({ ok: true, filename: "f.jpg" }), { status: 200 })));
    const r = await postSubmit({ id: "x", property: "p", date: "2025-12-14",
      amount: 1, category: "Travel", description: "d" });
    expect(r.filename).toBe("f.jpg");
  });

  it("postSubmit throws on 502 with server error message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      new Response(JSON.stringify({ ok: false, filename: "f.jpg", error: "Sheets down" }),
        { status: 502 })));
    await expect(postSubmit({ id: "x", property: "p", date: "2025-12-14",
      amount: 1, category: "Travel", description: "d" })).rejects.toThrow("Sheets down");
  });
});
