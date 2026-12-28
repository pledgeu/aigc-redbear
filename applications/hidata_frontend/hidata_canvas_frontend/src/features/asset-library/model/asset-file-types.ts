const formats: Record<string, { kind: string; mime: string; max: number }> = {
  avif: { kind: "image", mime: "image/avif", max: 20 },
  bmp: { kind: "image", mime: "image/bmp", max: 20 },
  jpg: { kind: "image", mime: "image/jpeg", max: 20 },
  jpeg: { kind: "image", mime: "image/jpeg", max: 20 },
  png: { kind: "image", mime: "image/png", max: 20 },
  webp: { kind: "image", mime: "image/webp", max: 20 },
  gif: { kind: "image", mime: "image/gif", max: 20 },
  mp4: { kind: "video", mime: "video/mp4", max: 200 },
  mov: { kind: "video", mime: "video/quicktime", max: 200 },
  webm: { kind: "video", mime: "video/webm", max: 200 },
  mp3: { kind: "audio", mime: "audio/mpeg", max: 50 },
  wav: { kind: "audio", mime: "audio/wav", max: 50 },
  ogg: { kind: "audio", mime: "audio/ogg", max: 50 },
  m4a: { kind: "audio", mime: "audio/mp4", max: 50 },
};

export const assetUploadAccept = Object.keys(formats)
  .map((extension) => `.${extension}`)
  .join(",");

export function validateAssetFile(file: File) {
  const format = formats[file.name.split(".").pop()?.toLowerCase() || ""];
  if (!format)
    throw new Error(
      "不支持此格式，请选择 JPG、PNG、WebP、GIF、MP4、MOV、WebM、MP3、WAV、OGG 或 M4A",
    );
  if (!file.size) throw new Error("文件为空");
  if (file.size > format.max * 1024 * 1024)
    throw new Error(`此类文件不能超过 ${format.max} MB`);
  return format;
}
