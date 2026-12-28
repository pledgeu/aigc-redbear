import { authFetch } from "@/shared/api/auth";
import { mockEnabled } from "@/shared/config/runtime";
export async function reviewApi<T>(
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  if (!path.startsWith("/api/project-review/")) throw new Error("无效审阅路径");
  signal?.throwIfAborted();
  if (mockEnabled)
    return (await import("../mocks/project-review-mock")).reviewMock(path) as T;
  const response = await authFetch(path, { signal, cache: "no-store" });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || result.code !== 200 || result.data == null)
    throw new Error(result.message || result.detail || "审阅加载失败");
  return result.data as T;
}
