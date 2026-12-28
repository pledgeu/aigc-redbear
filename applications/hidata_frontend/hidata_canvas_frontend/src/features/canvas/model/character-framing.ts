export type CharacterPoint = { x: number; y: number; visibility?: number };

/** Framing works before (and without) landmark detection. Full always contains the source. */
export function characterCrop(
  width: number,
  height: number,
  frame: "half" | "full",
  face: CharacterPoint[] = [],
  body: CharacterPoint[] = [],
) {
  if (frame === "full") return { x: 0, y: 0, width, height };
  const forehead = face[10],
    chin = face[152];
  const faceHeight = forehead && chin ? Math.abs(chin.y - forehead.y) : 0;
  const hips = [body[23], body[24]].filter(
    (p): p is CharacterPoint => !!p && (p.visibility ?? 0) > 0.6,
  );
  const center = forehead?.x ?? body[0]?.x ?? 0.5;
  const top = faceHeight > 0 ? Math.max(0, forehead!.y - faceHeight * 0.65) : 0;
  // Prefer the waist, then face proportions; a geometric crop remains available offline.
  const bottom =
    hips.length === 2
      ? (hips[0]!.y + hips[1]!.y) / 2
      : faceHeight > 0 && faceHeight < 0.22
        ? top + faceHeight * 4.5
        : faceHeight >= 0.22
          ? 1
          : 0.62;
  const cropHeight = Math.max(1, Math.min(height, (bottom - top) * height));
  const cropWidth = Math.max(1, Math.min(width, cropHeight * 0.75));
  return {
    x: Math.max(0, Math.min(width - cropWidth, center * width - cropWidth / 2)),
    y: Math.max(0, Math.min(height - cropHeight, top * height)),
    width: cropWidth,
    height: cropHeight,
  };
}

export function drawCharacterView(
  target: HTMLCanvasElement,
  source: HTMLImageElement | HTMLCanvasElement,
  frame: "half" | "full",
  face: CharacterPoint[] = [],
  body: CharacterPoint[] = [],
) {
  const width =
    source instanceof HTMLImageElement ? source.naturalWidth : source.width;
  const height =
    source instanceof HTMLImageElement ? source.naturalHeight : source.height;
  const crop = characterCrop(width, height, frame, face, body);
  target.width = Math.max(1, Math.round(crop.width));
  target.height = Math.max(1, Math.round(crop.height));
  target
    .getContext("2d")
    ?.drawImage(
      source,
      crop.x,
      crop.y,
      crop.width,
      crop.height,
      0,
      0,
      target.width,
      target.height,
    );
}
