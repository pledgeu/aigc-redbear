export type CollageLayout = "grid" | "horizontal" | "vertical";
export type CollageFit = "contain" | "cover";
export type CollageImage = { id: string; name: string; url: string };
export type CollageResult = {
  blob: Blob;
  width: number;
  height: number;
  sourceIds: string[];
};
export function getCollageGeometry(
  count: number,
  layout: CollageLayout,
  gap: number,
) {
  if (!Number.isInteger(count) || count < 2 || count > 16)
    throw new Error("请选择 2–16 张图片");
  if (!["grid", "horizontal", "vertical"].includes(layout))
    throw new Error("拼图布局无效");
  const spacing = Math.round(
    Math.max(0, Math.min(64, Number.isFinite(gap) ? gap : 0)),
  );
  const columns =
    layout === "horizontal"
      ? count
      : layout === "vertical"
        ? 1
        : Math.ceil(Math.sqrt(count));
  const rows = Math.ceil(count / columns);
  const size = (cell: number) => ({
    width: columns * cell + spacing * (columns + 1),
    height: rows * cell + spacing * (rows + 1),
  });
  let low = 1,
    high = 1024,
    cell = 1;
  while (low <= high) {
    const next = Math.floor((low + high) / 2),
      s = size(next);
    if (
      s.width <= 4096 &&
      s.height <= 4096 &&
      s.width * s.height <= 8_388_608
    ) {
      cell = next;
      low = next + 1;
    } else high = next - 1;
  }
  const dimensions = size(cell);
  return { columns, rows, cell, spacing, ...dimensions };
}
export function getCollagePlacement(
  width: number,
  height: number,
  cell: number,
  fit: CollageFit,
) {
  if (
    ![width, height, cell].every((n) => Number.isFinite(n) && n > 0) ||
    !["contain", "cover"].includes(fit)
  )
    throw new Error("图片尺寸或适配方式无效");
  const scale =
    fit === "cover"
      ? Math.max(cell / width, cell / height)
      : Math.min(cell / width, cell / height);
  return {
    width: width * scale,
    height: height * scale,
    x: (cell - width * scale) / 2,
    y: (cell - height * scale) / 2,
  };
}
/** Local browser pixels only. The caller owns upload, Canvas persistence and permissions. */
export async function createImageCollage(
  images: CollageImage[],
  options: {
    layout: CollageLayout;
    gap: number;
    background: string;
    fit: CollageFit;
  },
  readImage: (url: string, signal?: AbortSignal) => Promise<Blob>,
  signal: AbortSignal,
  onProgress?: (done: number, total: number) => void,
): Promise<CollageResult> {
  signal.throwIfAborted();
  if (
    new Set(images.map((i) => i.id)).size !== images.length ||
    images.some((i) => !i.id || !i.url)
  )
    throw new Error("拼图素材无效或重复");
  if (!/^#[0-9a-f]{6}$/i.test(options.background))
    throw new Error("背景颜色无效");
  if (!["contain", "cover"].includes(options.fit))
    throw new Error("适配方式无效");
  const geometry = getCollageGeometry(
    images.length,
    options.layout,
    options.gap,
  );
  const canvas = document.createElement("canvas");
  canvas.width = geometry.width;
  canvas.height = geometry.height;
  try {
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("浏览器无法创建拼图");
    ctx.fillStyle = options.background;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    for (let index = 0; index < images.length; index++) {
      signal.throwIfAborted();
      const image = images[index]!;
      let bitmap: ImageBitmap | undefined;
      try {
        const blob = await readImage(image.url, signal);
        signal.throwIfAborted();
        if (blob.size > 20 * 1024 * 1024)
          throw new Error("单张图片不能超过 20 MB");
        bitmap = await createImageBitmap(blob);
        signal.throwIfAborted();
        if (bitmap.width * bitmap.height > 64_000_000)
          throw new Error("原图像素过大，请先缩小图片");
        const placement = getCollagePlacement(
          bitmap.width,
          bitmap.height,
          geometry.cell,
          options.fit,
        );
        const x =
            geometry.spacing +
            (index % geometry.columns) * (geometry.cell + geometry.spacing),
          y =
            geometry.spacing +
            Math.floor(index / geometry.columns) *
              (geometry.cell + geometry.spacing);
        ctx.save();
        ctx.beginPath();
        ctx.rect(x, y, geometry.cell, geometry.cell);
        ctx.clip();
        ctx.drawImage(
          bitmap,
          x + placement.x,
          y + placement.y,
          placement.width,
          placement.height,
        );
        ctx.restore();
        onProgress?.(index + 1, images.length);
      } catch (cause) {
        if (signal.aborted) throw cause;
        throw new Error(
          `图片「${image.name}」处理失败：${cause instanceof Error ? cause.message : "无法读取图片"}`,
        );
      } finally {
        bitmap?.close();
      }
    }
    signal.throwIfAborted();
    const blob = await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(
        (value) =>
          value ? resolve(value) : reject(new Error("拼图编码失败，请重试")),
        "image/png",
      ),
    );
    signal.throwIfAborted();
    if (blob.size > 20 * 1024 * 1024)
      throw new Error("拼图超过 20 MB，请减少图片数量后重试");
    return {
      blob,
      width: geometry.width,
      height: geometry.height,
      sourceIds: images.map((i) => i.id),
    };
  } finally {
    canvas.width = 0;
    canvas.height = 0;
  }
}
