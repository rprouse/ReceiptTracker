import type { AppConfig, CaptureResponse } from "./types";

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
