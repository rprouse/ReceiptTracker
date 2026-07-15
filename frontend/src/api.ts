import type { AppConfig, CaptureResponse, SubmitPayload } from "./types";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`Request failed: ${res.status}`);
  return (await res.json()) as T;
}

export async function getConfig(): Promise<AppConfig> {
  return jsonOrThrow<AppConfig>(await fetch("/api/config"));
}

export async function postCapture(photo: File, property: string): Promise<CaptureResponse> {
  const form = new FormData();
  form.append("photo", photo);
  form.append("property", property);
  return jsonOrThrow<CaptureResponse>(
    await fetch("/api/capture", { method: "POST", body: form }));
}

export interface SubmitResult { ok: boolean; filename: string; error?: string; }

export async function postSubmit(p: SubmitPayload): Promise<SubmitResult> {
  const res = await fetch("/api/submit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(p),
  });
  const body = (await res.json().catch(() => ({}))) as Partial<SubmitResult>;
  if (!res.ok) {
    // A 502 from a Sheets outage still carries {ok:false, filename, error}.
    throw new Error(body.error ?? `Submit failed: ${res.status}`);
  }
  return body as SubmitResult;
}
