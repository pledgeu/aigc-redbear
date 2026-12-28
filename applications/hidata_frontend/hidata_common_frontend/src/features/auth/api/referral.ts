import { mockEnabled } from "@/shared/config/runtime";
export type Referral =
  | { code: string; kind: "personal" }
  | { code: string; kind?: "company"; company_name: string };
export async function resolveReferral(
  code: string,
  signal?: AbortSignal,
): Promise<Referral> {
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(code)) throw new Error("推广链接格式无效");
  if (mockEnabled && !code.toUpperCase().startsWith("P-")) {
    signal?.throwIfAborted();
    if (["missing", "disabled"].includes(code))
      throw new Error("推广链接不存在或已停用");
    const company = new URLSearchParams(window.location.search).get("company");
    return { code, company_name: company || "本地演示推广公司" };
  }
  const response = await fetch(`/api/referral/${encodeURIComponent(code)}`, {
    signal,
    credentials: "omit",
  });
  const payload = await response.json().catch(() => null);
  if (
    !response.ok ||
    !payload?.success ||
    typeof payload.data?.code !== "string" ||
    payload.data.code.toUpperCase() !== code.toUpperCase() ||
    (payload.data.kind !== "personal" && typeof payload.data.company_name !== "string")
  )
    throw new Error(payload?.message || "推广链接不可用，请确认后重试");
  return payload.data as Referral;
}
