// Keep original asset bytes for generation. Only the local editor gets this matte.
const masks = import.meta.glob<string>("./artwork/*-mask.webp", {
  eager: true,
  query: "?url",
  import: "default",
});
const decode = async (src: string) => {
  const img = new Image();
  img.src = src;
  await img.decode();
  return img;
};

function clearWhiteBorder(image: ImageData) {
  const { width: w, height: h, data } = image;
  const seen = new Uint8Array(w * h),
    queue = new Int32Array(w * h);
  let head = 0,
    tail = 0;
  function visit(i: number) {
    if (seen[i]) return;
    seen[i] = 1;
    const k = i * 4,
      lo = Math.min(data[k]!, data[k + 1]!, data[k + 2]!);
    if (
      data[k + 3] &&
      (lo < 233 || Math.max(data[k]!, data[k + 1]!, data[k + 2]!) - lo > 15)
    )
      return;
    data[k + 3] = 0;
    queue[tail++] = i;
  }
  for (let x = 0; x < w; x++) {
    visit(x);
    visit((h - 1) * w + x);
  }
  for (let y = 0; y < h; y++) {
    visit(y * w);
    visit(y * w + w - 1);
  }
  while (head < tail) {
    const i = queue[head++]!;
    if (i % w) visit(i - 1);
    if (i % w !== w - 1) visit(i + 1);
    if (i >= w) visit(i - w);
    if (i + w < w * h) visit(i + w);
  }
}

export async function characterCutout(blob: Blob, url: string) {
  const src = URL.createObjectURL(blob);
  try {
    const img = await decode(src),
      scale = Math.min(1, 1536 / Math.max(img.width, img.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(img.width * scale));
    canvas.height = Math.max(1, Math.round(img.height * scale));
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    const key = url.match(/\/images\/character-templates\/(\w+)\.jpg$/)?.[1];
    const bundled = key && masks[`./artwork/${key}-mask.webp`];
    let mask: HTMLCanvasElement | undefined;
    if (bundled) {
      ctx.drawImage(await decode(bundled), 0, 0, canvas.width, canvas.height);
      const m = ctx.getImageData(0, 0, canvas.width, canvas.height);
      for (let i = 0; i < m.data.length; i += 4) m.data[i + 3] = m.data[i]!;
      mask = document.createElement("canvas");
      mask.width = canvas.width;
      mask.height = canvas.height;
      mask.getContext("2d")!.putImageData(m, 0, 0);
    } else {
      // Use the person mask when available; preserve enclosed white clothing and eyes.
      try {
        const vision =
          await import("../../../features/canvas/model/character-preview");
        mask = await vision.characterPersonMask(img);
      } catch {
        /* CSP, unavailable WASM, or a portrait without a detectable pose */
      }
    }
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    if (mask) {
      ctx.globalCompositeOperation = "destination-in";
      ctx.drawImage(mask, 0, 0, canvas.width, canvas.height);
    } else {
      const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height);
      clearWhiteBorder(pixels);
      ctx.putImageData(pixels, 0, 0);
    }
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(
        (v) => (v ? resolve(v) : reject(new Error("人物预览处理失败"))),
        "image/png",
      ),
    );
  } finally {
    URL.revokeObjectURL(src);
  }
}
