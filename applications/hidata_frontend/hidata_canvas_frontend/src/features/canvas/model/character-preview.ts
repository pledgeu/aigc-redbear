import { drawCharacterView } from "./character-framing";
import {
  FaceLandmarker,
  PoseLandmarker,
  ImageSegmenter,
  FilesetResolver,
} from "@mediapipe/tasks-vision";
import simdLoader from "../../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.js?url";
import simdBinary from "../../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.wasm?url";
import plainLoader from "../../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_nosimd_internal.js?url";
import plainBinary from "../../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_nosimd_internal.wasm?url";

type Point = { x: number; y: number; visibility?: number };
let detector: Promise<FaceLandmarker> | undefined;
export async function detectCharacterFace(
  image: HTMLImageElement | HTMLCanvasElement,
) {
  if (!detector)
    detector = (async () => {
      const simd = await FilesetResolver.isSimdSupported();
      return FaceLandmarker.createFromOptions(
        {
          wasmLoaderPath: simd ? simdLoader : plainLoader,
          wasmBinaryPath: simd ? simdBinary : plainBinary,
        },
        {
          baseOptions: {
            modelAssetPath: `${import.meta.env.BASE_URL}models/character-studio/face_landmarker.task`,
            delegate: "CPU",
          },
          runningMode: "IMAGE",
          numFaces: 2,
          minFaceDetectionConfidence: 0.45,
          minFacePresenceConfidence: 0.45,
        },
      );
    })().catch((error) => {
      detector = undefined;
      throw error;
    });
  const faces = (await detector).detect(image).faceLandmarks;
  if (faces.length !== 1)
    throw new Error(
      faces.length
        ? "检测到多个人物，请使用单人角色图片进行局部预览"
        : "未识别到清晰正脸，仍可确认生成查看最终效果",
    );
  return faces[0]!;
}
let segmenter: Promise<ImageSegmenter> | undefined;
export async function characterPersonMask(image: HTMLImageElement) {
  if (!segmenter)
    segmenter = (async () => {
      const simd = await FilesetResolver.isSimdSupported();
      return ImageSegmenter.createFromOptions(
        {
          wasmLoaderPath: simd ? simdLoader : plainLoader,
          wasmBinaryPath: simd ? simdBinary : plainBinary,
        },
        {
          baseOptions: {
            modelAssetPath: `${import.meta.env.BASE_URL}models/character-studio/selfie_segmenter.tflite`,
            delegate: "CPU",
          },
          runningMode: "IMAGE",
          outputConfidenceMasks: true,
          outputCategoryMask: false,
        },
      );
    })().catch((error) => {
      segmenter = undefined;
      throw error;
    });
  let matte: HTMLCanvasElement | undefined;
  (await segmenter).segment(image, (result) => {
    const mask = result.confidenceMasks?.[0];
    if (!mask) return;
    const alpha = mask.getAsFloat32Array();
    matte = document.createElement("canvas");
    matte.width = mask.width;
    matte.height = mask.height;
    const ctx = matte.getContext("2d")!,
      pixels = ctx.createImageData(mask.width, mask.height);
    let foreground = 0;
    for (let i = 0; i < alpha.length; i++) {
      if (alpha[i]! > 0.7) foreground++;
      pixels.data[4 * i + 3] =
        Math.max(0, Math.min(1, (alpha[i]! - 0.12) / 0.76)) * 255;
    }
    if (foreground < alpha.length * 0.005) {
      matte = undefined;
      return;
    }
    ctx.putImageData(pixels, 0, 0);
  });
  return matte;
}
let bodyDetector: Promise<PoseLandmarker> | undefined;
export async function detectCharacterBody(image: HTMLImageElement) {
  if (!bodyDetector)
    bodyDetector = (async () => {
      const simd = await FilesetResolver.isSimdSupported();
      return PoseLandmarker.createFromOptions(
        {
          wasmLoaderPath: simd ? simdLoader : plainLoader,
          wasmBinaryPath: simd ? simdBinary : plainBinary,
        },
        {
          baseOptions: {
            modelAssetPath: `${import.meta.env.BASE_URL}models/character-studio/pose_landmarker_lite.task`,
            delegate: "CPU",
          },
          runningMode: "IMAGE",
          numPoses: 2,
          minPoseDetectionConfidence: 0.55,
          minPosePresenceConfidence: 0.55,
        },
      );
    })().catch((error) => {
      bodyDetector = undefined;
      throw error;
    });
  const poses = (await bodyDetector).detect(image).landmarks;
  if (poses.length !== 1)
    throw new Error(
      "请使用清晰单人全身照进行身材预览，其他图片可通过 AI 生成查看效果",
    );
  return poses[0]!;
}
/** Full-body photos often contain a face too small for the initial detector. */
export async function detectCharacterFaceFromBody(
  image: HTMLImageElement,
  body: Point[],
) {
  const nose = body[0],
    left = body[11],
    right = body[12];
  if (
    !nose ||
    !left ||
    !right ||
    [nose, left, right].some((p) => (p.visibility ?? 0) < 0.65)
  )
    throw new Error("正脸不够清晰");
  const width = image.naturalWidth,
    height = image.naturalHeight;
  const size = Math.min(
    width,
    height,
    Math.max(32, Math.abs(left.x - right.x) * width * 1.2),
  );
  const x = Math.max(0, Math.min(width - size, nose.x * width - size / 2));
  const y = Math.max(0, Math.min(height - size, nose.y * height - size * 0.55));
  const crop = document.createElement("canvas");
  crop.width = crop.height = 512;
  crop.getContext("2d")!.drawImage(image, x, y, size, size, 0, 0, 512, 512);
  const points = await detectCharacterFace(crop);
  return points.map((p) => ({
    ...p,
    x: (x + p.x * size) / width,
    y: (y + p.y * size) / height,
  }));
}
const vertex = `attribute vec2 position; varying vec2 uv; void main(){uv=vec2((position.x+1.0)*.5,(1.0-position.y)*.5);gl_Position=vec4(position,0.,1.);}`;
const fragment = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
varying vec2 uv; uniform sampler2D photo; uniform vec2 pixel;
uniform vec2 centers[24]; uniform vec2 radii[24]; uniform vec2 scales[24]; uniform vec2 offsets[24];
uniform vec2 faceCenter; uniform vec2 faceRadius; uniform vec2 eyeL; uniform vec2 eyeR; uniform vec2 mouth;
uniform float freckles; uniform float smoothness; uniform float textureAmount; uniform float brightness; uniform float whiten; uniform float rosy;
float ellipse(vec2 p,vec2 c,vec2 r){return 1.0-smoothstep(.65,1.0,length((p-c)/max(r,vec2(.001))));}
float hash(vec2 p){vec3 h=fract(vec3(p.xyx)*.1031);h+=dot(h,h.yzx+33.33);return fract((h.x+h.y)*h.z);}
void main(){vec2 p=uv;
for(int i=0;i<24;i++){float w=pow(max(0.,1.-length((p-centers[i])/max(radii[i],vec2(.001)))),2.);p=centers[i]+(p-centers[i])/(1.+scales[i]*w)-offsets[i]*w;}
p=clamp(p,vec2(0.),vec2(1.)); vec4 original=texture2D(photo,p);vec3 color=original.rgb;
float skin=ellipse(p,faceCenter,faceRadius)* (1.-ellipse(p,eyeL,faceRadius*vec2(.36,.17)))*(1.-ellipse(p,eyeR,faceRadius*vec2(.36,.17)))*(1.-ellipse(p,mouth,faceRadius*vec2(.47,.19)));
vec2 d=pixel*2.;vec3 blur=(texture2D(photo,p+vec2(d.x,0.)).rgb+texture2D(photo,p-vec2(d.x,0.)).rgb+texture2D(photo,p+vec2(0.,d.y)).rgb+texture2D(photo,p-vec2(0.,d.y)).rgb)*.25;
float edge=1.-smoothstep(.04,.20,length(color-blur));color=mix(color,blur,smoothness*.72*skin*edge*(1.-freckles*.7));
color+=(original.rgb-blur)*textureAmount*1.3*skin;
color=mix(color,color+vec3(.16)*brightness+vec3(.12,.13,.15)*whiten,skin);
float cheeks=ellipse(p,faceCenter+faceRadius*vec2(-.5,.17),faceRadius*vec2(.38,.24))+ellipse(p,faceCenter+faceRadius*vec2(.5,.17),faceRadius*vec2(.38,.24));
color=mix(color,vec3(.9,.35,.38),rosy*.18*cheeks);
vec2 local=(p-faceCenter)/max(faceRadius,vec2(.001));vec2 grid=clamp(faceRadius/pixel/5.,vec2(5.),vec2(22.,26.));vec2 cell=floor(local*grid);
vec2 dotCenter=vec2(hash(cell),hash(cell+vec2(53.7,19.2)))*.7+.15;
float speck=1.-smoothstep(.07,.17,length(fract(local*grid)-dotCenter));
float scatter=step(.58,hash(cell+vec2(7.,31.)))*speck*clamp(cheeks,0.,1.)*skin;
color=mix(color,color*vec3(.57,.42,.32),scatter*freckles*.72);
gl_FragColor=vec4(clamp(color,0.,1.),original.a);}`;

/** Local, landmark-anchored adjustments can be saved directly or guide AI generation. */
export function createCharacterPreview(
  canvas: HTMLCanvasElement,
  image: HTMLImageElement,
  points: Point[],
  body: Point[] = [],
) {
  const gl = canvas.getContext("webgl", {
    alpha: true,
    premultipliedAlpha: false,
  });
  if (!gl) throw new Error("当前设备不支持实时预览，可确认生成查看效果");
  const compile = (kind: number, source: string) => {
    const shader = gl.createShader(kind)!;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      gl.deleteShader(shader);
      throw new Error("实时预览暂不可用，可确认生成查看效果");
    }
    return shader;
  };
  const vs = compile(gl.VERTEX_SHADER, vertex),
    fs = compile(gl.FRAGMENT_SHADER, fragment);
  const program = gl.createProgram()!;
  gl.attachShader(program, vs);
  gl.attachShader(program, fs);
  gl.linkProgram(program);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    gl.deleteProgram(program);
    throw new Error("实时预览初始化失败");
  }
  gl.useProgram(program);
  const buffer = gl.createBuffer()!;
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(
    gl.ARRAY_BUFFER,
    new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
    gl.STATIC_DRAW,
  );
  const position = gl.getAttribLocation(program, "position");
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
  const texture = gl.createTexture()!;
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
  const ratio = Math.min(
    1,
    1400 / Math.max(image.naturalWidth, image.naturalHeight),
  );
  canvas.width = Math.round(image.naturalWidth * ratio);
  canvas.height = Math.round(image.naturalHeight * ratio);
  gl.viewport(0, 0, canvas.width, canvas.height);
  const point = (index: number) => points[index] || { x: -2, y: -2 };
  const average = (a: number, b: number): Point => ({
    x: (point(a).x + point(b).x) / 2,
    y: (point(a).y + point(b).y) / 2,
  });
  const face = average(234, 454),
    eyeL = average(362, 263),
    eyeR = average(33, 133),
    mouth = average(13, 14);
  face.y = (point(10).y + point(152).y) / 2;
  const rx = Math.max(0.001, Math.abs(point(454).x - point(234).x) / 2),
    ry = Math.max(0.001, Math.abs(point(152).y - point(10).y) / 2);
  const uniform2 = (name: string, a: number, b: number) =>
    gl.uniform2f(gl.getUniformLocation(program, name), a, b);
  uniform2("pixel", 1 / image.naturalWidth, 1 / image.naturalHeight);
  uniform2("faceCenter", face.x, face.y);
  uniform2("faceRadius", rx, ry);
  for (const [key, p] of Object.entries({ eyeL, eyeR, mouth }))
    uniform2(key, p.x, p.y);
  const render = (values: Record<string, number>) => {
    const value = (key: string) =>
      Math.max(-1, Math.min(1, (Number(values[key]) || 0) / 100));
    const centers: number[] = [],
      radii: number[] = [],
      scales: number[] = [],
      offsets: number[] = [];
    const warp = (
      p: Point,
      w: number,
      h: number,
      sx = 0,
      sy = 0,
      dx = 0,
      dy = 0,
    ) => {
      centers.push(p.x, p.y);
      radii.push(w, h);
      scales.push(sx, sy);
      offsets.push(dx, dy);
    };
    if (points.length) {
      warp(face, rx * 1.5, ry * 1.4, value("faceWidth") * 0.25, 0);
      for (const [eye, key, sign] of [
        [eyeL, "eyeLeft", 1],
        [eyeR, "eyeRight", -1],
      ] as const)
        warp(
          eye,
          rx * 0.6,
          ry * 0.3,
          value(key) * 0.5 + value("eyeWidth") * 0.3,
          value(key) * 0.5 + value("eyeHeight") * 0.35,
          value("eyeDistance") * rx * 0.12 * sign,
          -value("eyeVertical") * ry * 0.12,
        );
      for (const [eye, sign] of [
        [eyeL, 1],
        [eyeR, -1],
      ] as const)
        warp(
          { x: eye.x, y: eye.y - ry * 0.22 },
          rx * 0.5,
          ry * 0.2,
          0,
          value("browThickness") * 0.45,
          value("browDistance") * rx * 0.12 * sign,
          -value("browHeight") * ry * 0.1,
        );
      warp(
        point(1),
        rx * 0.45,
        ry * 0.45,
        value("noseWidth") * 0.35,
        value("noseHeight") * 0.2,
      );
      warp(
        mouth,
        rx * 0.65,
        ry * 0.28,
        value("mouthWidth") * 0.35,
        value("lipFullness") * 0.5,
      );
      warp(point(152), rx * 0.8, ry * 0.4, 0, 0, 0, value("chin") * ry * 0.16);
      for (const index of [172, 397])
        warp(point(index), rx * 0.6, ry * 0.5, value("jaw") * 0.25, 0);
    }
    // Warp only visible joints; hidden or cropped limbs must not be guessed.
    const visible = (...ids: number[]) =>
      ids.every((id) => {
        const p = body[id];
        return (
          p &&
          (p.visibility ?? 0) >= 0.65 &&
          p.x > 0.02 &&
          p.x < 0.98 &&
          p.y > 0.02 &&
          p.y < 0.98
        );
      });
    const middle = (a: Point, b: Point) => ({
      x: (a.x + b.x) / 2,
      y: (a.y + b.y) / 2,
    });
    const availableBody: string[] = [];
    if (visible(11, 12, 23, 24)) {
      const shoulder = middle(body[11]!, body[12]!);
      const hip = middle(body[23]!, body[24]!);
      const width = Math.abs(body[11]!.x - body[12]!.x);
      const height = hip.y - shoulder.y;
      if (width > 0.04 && height > 0.08) {
        const torso = middle(shoulder, hip);
        availableBody.push("shoulders", "bodyWidth", "waist");
        warp(torso, width * 0.85, height * 0.95, value("bodyWidth") * 0.24);
        warp(shoulder, width * 0.85, height * 0.38, value("shoulders") * 0.22);
        warp(
          { x: torso.x, y: shoulder.y + height * 0.72 },
          width * 0.65,
          height * 0.45,
          value("waist") * 0.3,
        );
        for (const [key, segments] of [
          [
            "arms",
            [
              [11, 13],
              [13, 15],
              [12, 14],
              [14, 16],
            ],
          ],
          [
            "legWidth",
            [
              [23, 25],
              [25, 27],
              [24, 26],
              [26, 28],
            ],
          ],
        ] as const) {
          // Both sides must be measurable before previewing a symmetric adjustment.
          if (!segments.every(([a, b]) => visible(a, b))) continue;
          availableBody.push(key);
          for (const [a, b] of segments) {
            const first = body[a]!,
              last = body[b]!;
            const length = Math.hypot(first.x - last.x, first.y - last.y);
            const radius = width * (key === "arms" ? 0.24 : 0.34);
            const horizontal =
              Math.abs(first.y - last.y) < Math.abs(first.x - last.x);
            warp(
              middle(first, last),
              horizontal ? length * 0.7 : radius,
              horizontal ? radius : length * 0.7,
              horizontal ? 0 : value(key) * 0.28,
              horizontal ? value(key) * 0.28 : 0,
            );
          }
        }
      }
    }
    while (centers.length < 48) warp(face, 0.001, 0.001);
    for (const [key, array] of Object.entries({
      centers,
      radii,
      scales,
      offsets,
    }))
      gl.uniform2fv(
        gl.getUniformLocation(program, `${key}[0]`),
        new Float32Array(array),
      );
    for (const [key, id] of Object.entries({
      freckles: "freckles",
      smoothness: "smooth",
      textureAmount: "texture",
      brightness: "brightness",
      whiten: "whiten",
      rosy: "rosy",
    }))
      gl.uniform1f(gl.getUniformLocation(program, key), value(id));
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    return availableBody;
  };
  return {
    render,
    drawView: (
      target: HTMLCanvasElement,
      frame: "half" | "full",
      original: boolean,
    ) => {
      drawCharacterView(target, original ? image : canvas, frame, points, body);
    },
    dispose: () => {
      gl.deleteTexture(texture);
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}
