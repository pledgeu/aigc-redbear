import { authFetch } from "../../../shared/api/auth";
import { MAX_TRIM_BYTES } from "../model/media-trim";

/** Owned bytes endpoint avoids private OSS redirects/CORS; never send credentials to a source URL. */
export async function readTrimSource(
  url: string,
  signal: AbortSignal,
): Promise<Blob> {
  const local = url.startsWith("blob:");
  const response = await (local ? fetch : authFetch)(
    local ? url : `/api/upload/media-content?url=${encodeURIComponent(url)}`,
    { signal },
  );
  if (!response.ok)
    throw new Error(
      `素材读取失败（${response.status}），请确认已登录且素材仍可访问`,
    );
  if (Number(response.headers.get("content-length")) > MAX_TRIM_BYTES) {
    await response.body?.cancel();
    throw new Error("素材超过 256 MB，请使用较小的文件进行裁切");
  }
  const reader = response.body?.getReader();
  if (!reader) throw new Error("浏览器无法读取素材内容");
  const parts: ArrayBuffer[] = [];
  let size = 0;
  try {
    for (;;) {
      signal.throwIfAborted();
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_TRIM_BYTES)
        throw new Error("素材超过 256 MB，请使用较小的文件进行裁切");
      parts.push(value.slice().buffer);
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  if (!size) throw new Error("素材内容为空");
  return new Blob(parts, { type: response.headers.get("content-type") || "" });
}
