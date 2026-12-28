import { canvasImageContentUrl } from "../model/media-presentation.ts";
import { readApiResponse } from "./read-api-response.ts";

export type CanvasImageSourceReaderOptions = {
  hasAuthSession: () => boolean;
  authFetch: typeof fetch;
  fetchLocal?: typeof fetch;
};

/** Read local images directly and owned remote media through the authenticated byte endpoint. */
export const createCanvasImageSourceReader = (
  options: CanvasImageSourceReaderOptions,
) => {
  const fetchImageSourceBlob = async (src: string) => {
    const normalized = String(src || "").trim();
    if (!normalized) throw new Error("图片读取失败");

    if (/^(?:blob|data):/i.test(normalized)) {
      const response = await (options.fetchLocal || fetch)(normalized);
      if (response.ok) return await response.blob();
      throw new Error("图片读取失败");
    }

    // The local user cache is not proof of a cookie session. Let authFetch
    // validate the server session and perform its shared 401 refresh/retry.
    // Always ask the authenticated same-origin endpoint for owned media.
    // In production `/api/upload/content/{id}` redirects to private OSS;
    // following that redirect from fetch() is blocked by OSS CORS and was
    // the shared cause of editor, grid-cut and AI image-tool failures.
    const response = await options.authFetch(canvasImageContentUrl(normalized));
    if (response.ok) return await response.blob();
    const data = await readApiResponse(response);
    throw new Error(data.message || data.detail || "图片读取失败");
  };

  return fetchImageSourceBlob;
};
