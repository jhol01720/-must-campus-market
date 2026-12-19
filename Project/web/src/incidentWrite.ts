import { api, ApiError } from "./api";
type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export type CaseReceipt = {
  case_id: number;
  event_id?: number;
  version?: number;
};
type Transport = (path: string, options: RequestInit) => Promise<CaseReceipt>;
export async function submitCaseWrite(
  store: Store,
  user: number,
  path: string,
  value: object,
  transport: Transport = api<CaseReceipt>,
) {
  const body = JSON.stringify(value);
  const hash = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(body),
  );
  const fingerprint = Array.from(new Uint8Array(hash), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
  const key = "mcm.incident." + user + "." + path + "." + fingerprint;
  const id = store.getItem(key) || crypto.randomUUID();
  store.setItem(key, id);
  try {
    const result = await transport(path, {
      method: "POST",
      body,
      headers: { "X-Operation-Id": id },
    });
    store.removeItem(key);
    return result;
  } catch (e) {
    if (e instanceof ApiError && !e.uncertain && e.status < 500)
      store.removeItem(key);
    throw e;
  }
}
