export type SubtitleRegion = {
  x: number;
  y: number;
  width: number;
  height: number;
};

export function validateSubtitleRegion(
  width: number,
  height: number,
  region: SubtitleRegion,
) {
  if (
    ![width, height, region.x, region.y, region.width, region.height].every(
      Number.isInteger,
    ) ||
    width <= 0 ||
    height <= 0 ||
    width * height > 8_294_400
  )
    throw new Error("视频尺寸无效或超过4K范围");
  if (
    region.x < 0 ||
    region.y < 0 ||
    region.width <= 0 ||
    region.height <= 0 ||
    region.x + region.width > width ||
    region.y + region.height > height
  )
    throw new Error("请在视频画面内框选字幕区域");
  if ((region.width * region.height) / (width * height) > 0.35)
    throw new Error("字幕修复区域不能超过画面的35%");
}

export async function createSubtitleMask(
  width: number,
  height: number,
  region: SubtitleRegion,
): Promise<File> {
  validateSubtitleRegion(width, height, region);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("浏览器无法生成精准蒙版");
  context.fillStyle = "#000";
  context.fillRect(0, 0, width, height);
  context.fillStyle = "#fff";
  context.fillRect(region.x, region.y, region.width, region.height);
  const blob = await new Promise<Blob>((resolve, reject) =>
    canvas.toBlob(
      (value) => (value ? resolve(value) : reject(new Error("蒙版编码失败"))),
      "image/png",
    ),
  );
  return new File([blob], "subtitle-mask.png", { type: "image/png" });
}
