export type TrimMediaKind = "video" | "audio";
export const MAX_TRIM_BYTES = 256 * 1024 * 1024;

export function validateTrimRange(
  start: number,
  end: number,
  duration: number,
) {
  if (
    ![start, end, duration].every(Number.isFinite) ||
    duration <= 0 ||
    start < 0 ||
    end > duration ||
    end - start < 0.01
  ) {
    throw new Error(
      "请选择有效的起止时间，结束时间须大于开始时间且不超过原始时长",
    );
  }
}

export type TrimMediaResult = {
  file: File;
  start: number;
  end: number;
  duration: number;
};

/** Offline timestamp-based conversion; never record playback or round to keyframes. */
export async function trimMedia(
  blob: Blob,
  options: {
    kind: TrimMediaKind;
    start: number;
    end: number;
    name: string;
    signal: AbortSignal;
    progress: (value: number) => void;
  },
): Promise<TrimMediaResult> {
  const m = await import("mediabunny");
  const check = () => options.signal.throwIfAborted();
  check();
  if (blob.size > MAX_TRIM_BYTES)
    throw new Error("素材超过 256 MB，请使用较小的文件进行裁切");
  const input = new m.Input({
    source: new m.BlobSource(blob),
    formats: m.ALL_FORMATS,
  });
  let conversion: import("mediabunny").Conversion | undefined;
  let output: InstanceType<typeof m.Output> | undefined;
  let complete = false;
  const abort = () => {
    void conversion?.cancel().catch(() => {});
  };
  options.signal.addEventListener("abort", abort, { once: true });
  try {
    const duration = await input.computeDuration();
    validateTrimRange(options.start, options.end, duration);
    const video = await input.getPrimaryVideoTrack();
    const audio = await input.getPrimaryAudioTrack();
    if (options.kind === "video" ? !video : !audio)
      throw new Error("素材中没有可裁切的媒体轨道");
    check();
    let extension = "wav",
      mime = "audio/wav";
    let format: InstanceType<typeof m.OutputFormat> = new m.WavOutputFormat();
    let videoCodec: "avc" | "vp9" = "avc";
    let audioCodec: "aac" | "opus" | "pcm-s16" = "pcm-s16";
    if (options.kind === "video" && video) {
      const config = { width: video.displayWidth, height: video.displayHeight };
      if (
        (await m.canEncodeVideo("avc", config)) &&
        (!audio || (await m.canEncodeAudio("aac")))
      ) {
        format = new m.Mp4OutputFormat({ fastStart: "in-memory" });
        extension = "mp4";
        mime = "video/mp4";
        audioCodec = "aac";
      } else if (
        (await m.canEncodeVideo("vp9", config)) &&
        (!audio || (await m.canEncodeAudio("opus")))
      ) {
        format = new m.WebMOutputFormat();
        extension = "webm";
        mime = "video/webm";
        videoCodec = "vp9";
        audioCodec = "opus";
      } else {
        throw new Error(
          "当前浏览器没有可用的视频编码器，请使用新版 Chrome 或 Edge 后重试",
        );
      }
    }
    check();
    const target = new m.BufferTarget();
    const maxOutputBytes = (options.kind === "audio" ? 50 : 200) * 1024 * 1024;
    let bytes = 0;
    // Enforce the limit while writing, before a large output fills memory.
    target.onwrite = (_start, end) => {
      bytes = Math.max(bytes, end);
      if (bytes > maxOutputBytes)
        throw new Error(
          `裁切结果超过 ${options.kind === "audio" ? 50 : 200} MB，请缩短选取范围`,
        );
    };
    output = new m.Output({ format, target });
    conversion = await m.Conversion.init({
      input,
      output,
      tracks: "primary",
      copy: false,
      trim: { start: options.start, end: options.end },
      video:
        options.kind === "audio"
          ? { discard: true }
          : { codec: videoCodec, quality: m.QUALITY_HIGH },
      audio: { codec: audioCodec },
      showWarnings: false,
    });
    check();
    if (
      !conversion.isValid ||
      conversion.discardedTracks.some(
        (track) => track.reason !== "discarded_by_user",
      )
    ) {
      throw new Error(
        "当前浏览器无法完整解码此素材，无法保留画面或声音；请转换为常见 MP4、MP3 或 WAV 格式后重试",
      );
    }
    conversion.onProgress = (value) => {
      check();
      options.progress(value);
    };
    await conversion.execute();
    check();
    if (!target.buffer?.byteLength)
      throw new Error("裁切结果为空，请重新选择范围");
    complete = true;
    const name =
      options.name.replace(/\.[^.]+$/, "").replace(/[\\/:*?"<>|]/g, "_") ||
      "素材";
    return {
      file: new File(
        [target.buffer],
        `${name}-${options.start}-${options.end}.${extension}`,
        { type: mime },
      ),
      start: options.start,
      end: options.end,
      duration: options.end - options.start,
    };
  } finally {
    options.signal.removeEventListener("abort", abort);
    if (!complete) await output?.cancel().catch(() => {});
    input.dispose();
  }
}

export async function inspectTrimMedia(blob: Blob, kind: TrimMediaKind) {
  const m = await import("mediabunny");
  const input = new m.Input({
    source: new m.BlobSource(blob),
    formats: m.ALL_FORMATS,
  });
  try {
    const track =
      kind === "video"
        ? await input.getPrimaryVideoTrack()
        : await input.getPrimaryAudioTrack();
    const duration = await input.computeDuration();
    if (!track || !Number.isFinite(duration) || duration <= 0)
      throw new Error("无法读取素材时长或媒体轨道");
    return duration;
  } finally {
    input.dispose();
  }
}
