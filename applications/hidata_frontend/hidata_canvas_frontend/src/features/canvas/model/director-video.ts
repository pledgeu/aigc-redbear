import { fixWebmDuration } from "@fix-webm-duration/fix";
export function directorVideoMime() {
  if (
    typeof MediaRecorder === "undefined" ||
    typeof HTMLCanvasElement === "undefined" ||
    !HTMLCanvasElement.prototype.captureStream
  )
    return "";
  return (
    ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"].find(
      (type) => MediaRecorder.isTypeSupported(type),
    ) || ""
  );
}
/** Real-time, silent preview recording. It is deliberately not an offline encoder. */
export async function recordDirectorCanvas(
  canvas: HTMLCanvasElement,
  options: {
    duration: number;
    signal: AbortSignal;
    render: (seconds: number) => void;
    progress: (seconds: number) => void;
  },
): Promise<Blob> {
  const mimeType = directorVideoMime();
  if (!mimeType)
    throw new Error("当前浏览器不支持 WebM 录制，请使用新版 Chrome 或 Edge");
  if (options.signal.aborted) throw new Error("已取消录制");
  if (document.hidden) throw new Error("请保持导演台页面在前台后录制");
  if (
    !Number.isFinite(options.duration) ||
    options.duration < 1 ||
    options.duration > 60
  )
    throw new Error("视频时长需为 1–60 秒");
  options.render(0);
  const stream = canvas.captureStream(24);
  let recorder: MediaRecorder;
  try {
    recorder = new MediaRecorder(stream, {
      mimeType,
      videoBitsPerSecond: 4_000_000,
    });
  } catch (error) {
    stream.getTracks().forEach((track) => track.stop());
    throw error;
  }
  return new Promise<Blob>((resolve, reject) => {
    let raf = 0,
      timer = 0,
      size = 0,
      failure: Error | undefined,
      finished = false,
      started = 0,
      elapsed = 0;
    const chunks: Blob[] = [];
    const stop = (error?: Error) => {
      if (finished) return;
      finished = true;
      failure = error;
      elapsed = performance.now() - started;
      cancelAnimationFrame(raf);
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
      options.signal.removeEventListener("abort", aborted);
      if (recorder.state !== "inactive") recorder.stop();
      else {
        stream.getTracks().forEach((track) => track.stop());
        reject(error || new Error("录制未启动"));
      }
    };
    const aborted = () => stop(new Error("已取消录制"));
    const visibility = () => {
      if (document.hidden)
        stop(new Error("录制因页面进入后台而中止，请保持导演台页面在前台重试"));
    };
    recorder.ondataavailable = (event) => {
      size += event.data.size;
      if (size > 64 * 1024 * 1024) {
        failure = new Error("预演视频超过 64 MB，请缩短时长");
        stop(failure);
        return;
      }
      if (event.data.size) chunks.push(event.data);
    };
    recorder.onerror = () => stop(new Error("浏览器视频编码失败，请重试"));
    recorder.onstop = async () => {
      stream.getTracks().forEach((track) => track.stop());
      if (failure) reject(failure);
      else if (!size) reject(new Error("没有录制到画面，请重试"));
      else {
        try {
          resolve(
            await fixWebmDuration(
              new Blob(chunks, { type: "video/webm" }),
              elapsed,
              { logger: false },
            ),
          );
        } catch {
          reject(new Error("视频时长信息处理失败，请重新录制"));
        }
      }
    };
    document.addEventListener("visibilitychange", visibility);
    options.signal.addEventListener("abort", aborted, { once: true });
    try {
      recorder.start(500);
      started = performance.now();
      let previous = started;
      const tick = (now: number) => {
        if (finished) return;
        if (now - previous > 2000) {
          stop(new Error("录制渲染中断，请减少片场模型后重试"));
          return;
        }
        previous = now;
        const time = Math.min(options.duration, (now - started) / 1000);
        try {
          options.render(time);
          options.progress(time);
        } catch (error) {
          stop(error instanceof Error ? error : new Error("录制失败"));
          return;
        }
        if (time >= options.duration) stop();
        else raf = requestAnimationFrame(tick);
      };
      raf = requestAnimationFrame(tick);
      timer = window.setTimeout(
        () => stop(new Error("录制超时，请保持页面在前台重试")),
        (options.duration + 5) * 1000,
      );
    } catch (error) {
      stop(error instanceof Error ? error : new Error("无法开始录制"));
    }
  });
}

export type DirectorVideoFormat = "mp4" | "webm";
/** Deterministic H.264 frames with timestamps; no recording clock or screen capture. */
export async function encodeDirectorMp4(
  canvas: HTMLCanvasElement,
  options: {
    duration: number;
    signal: AbortSignal;
    render: (time: number) => void;
    progress: (time: number) => void;
  },
): Promise<Blob> {
  const {
    Output,
    BufferTarget,
    Mp4OutputFormat,
    CanvasSource,
    Quality,
    canEncodeVideo,
  } = await import("mediabunny");
  const check = () => {
    if (options.signal.aborted) throw new Error("已取消导出");
  };
  check();
  if (
    !Number.isFinite(options.duration) ||
    options.duration < 1 ||
    options.duration > 60
  )
    throw new Error("视频时长需为 1–60 秒");
  const quality = new Quality({ bitrate: 4_000_000 });
  if (
    !(await canEncodeVideo("avc", {
      width: canvas.width,
      height: canvas.height,
      quality,
      frameRate: 24,
    }))
  )
    throw new Error(
      "当前浏览器没有可用的 H.264 编码器，请使用支持 WebCodecs 的 Chrome / Edge，或选择 WebM",
    );
  check();
  const target = new BufferTarget(),
    output = new Output({
      format: new Mp4OutputFormat({ fastStart: "in-memory" }),
      target,
    });
  let bytes = 0,
    complete = false;
  const source = new CanvasSource(canvas, {
    codec: "avc",
    quality,
    keyFrameInterval: 1,
    onEncodedPacket(packet) {
      bytes += packet.data.byteLength;
      if (bytes > 64 * 1024 * 1024)
        throw new Error("视频超过 64 MB，请缩短时长");
    },
  });
  output.addVideoTrack(source);
  const abort = () => {
    void output.cancel().catch(() => {});
  };
  options.signal.addEventListener("abort", abort, { once: true });
  try {
    await output.start();
    const frames = Math.ceil(options.duration * 24);
    for (let i = 0; i < frames; i++) {
      check();
      const time = i / 24,
        duration = Math.min(1 / 24, options.duration - time);
      options.render(time);
      await source.add(time, duration, { keyFrame: i % 24 === 0 });
      options.progress(Math.min(options.duration, time + duration));
      if (i % 6 === 0) await new Promise((resolve) => setTimeout(resolve, 0));
    }
    check();
    source.close();
    await output.finalize();
    check();
    if (!target.buffer?.byteLength) throw new Error("MP4 编码结果为空");
    complete = true;
    return new Blob([target.buffer], { type: "video/mp4" });
  } catch (error) {
    check();
    throw error;
  } finally {
    options.signal.removeEventListener("abort", abort);
    if (!complete) await output.cancel().catch(() => {});
  }
}
