type UploadActions<T> = {
  createTicket: () => Promise<unknown>;
  complete: (fileId: number) => Promise<T>;
  legacyUpload: () => Promise<T>;
  ticketUnavailable: (error: unknown) => boolean;
};

const invalidTicket = () => new Error("上传票据格式无效，请重试。");

function storageRequest(ticket: unknown, file: File) {
  if (!ticket || typeof ticket !== "object") throw invalidTicket();
  const { file_id: fileId, upload } = ticket as Record<string, unknown>;
  if (
    typeof fileId !== "number" ||
    !Number.isSafeInteger(fileId) ||
    fileId < 1 ||
    !upload ||
    typeof upload !== "object"
  )
    throw invalidTicket();
  const {
    method,
    url,
    headers: signedHeaders,
  } = upload as Record<string, unknown>;
  if (
    method !== "PUT" ||
    typeof url !== "string" ||
    !signedHeaders ||
    typeof signedHeaders !== "object" ||
    Array.isArray(signedHeaders)
  )
    throw invalidTicket();
  let target: URL;
  const headers = new Headers();
  try {
    target = new URL(url);
    if (
      target.protocol !== "https:" ||
      target.username ||
      target.password ||
      target.hash
    )
      throw invalidTicket();
    for (const [name, value] of Object.entries(signedHeaders)) {
      if (typeof value !== "string" || /[\r\n]/.test(value))
        throw invalidTicket();
      headers.append(name, value);
    }
  } catch {
    throw invalidTicket();
  }
  // Content-Length participates in the object-store signature. Browsers forbid
  // setting it explicitly, but generate the same length for the File body.
  if (headers.get("Content-Length") !== String(file.size))
    throw invalidTicket();
  headers.delete("Content-Length");
  return { fileId, target, headers };
}

export async function uploadWithTicket<T>(
  file: File,
  signal: AbortSignal,
  actions: UploadActions<T>,
  put: typeof fetch = fetch,
): Promise<T> {
  signal.throwIfAborted();
  // The shared site's signed OSS PUT permits its own web origin. Keep standalone sites on
  // the authenticated multipart endpoint until the bucket also allows it.
  if (import.meta.env?.VITE_HISPEED_HIDATA_AUTH === "true" ||
      import.meta.env?.VITE_HISPEED_MULTIPART_UPLOAD === "true")
    return actions.legacyUpload();
  let ticket: unknown;
  try {
    ticket = await actions.createTicket();
  } catch (error) {
    signal.throwIfAborted();
    if (!actions.ticketUnavailable(error)) throw error;
    return actions.legacyUpload();
  }
  signal.throwIfAborted();
  const { fileId, target, headers } = storageRequest(ticket, file);
  // Never use authFetch here: the signed storage URL is a separate origin and
  // must receive only its signed headers, without app credentials or redirects.
  const sent = await put(target, {
    method: "PUT",
    headers,
    body: file,
    credentials: "omit",
    referrerPolicy: "no-referrer",
    redirect: "error",
    signal,
  });
  signal.throwIfAborted();
  if (!sent.ok) throw new Error("文件直传未完成，请重试。");
  return actions.complete(fileId);
}
