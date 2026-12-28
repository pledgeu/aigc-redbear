import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
export const directorModelLimit = 20 * 1024 * 1024;
export function inspectDirectorGlb(buffer: ArrayBuffer) {
  const data = new DataView(buffer),
    fail = (message: string): never => {
      throw new Error(message);
    };
  if (buffer.byteLength < 20 || buffer.byteLength > directorModelLimit)
    fail("请选择 20 MB 以内的 GLB 文件");
  if (
    data.getUint32(0, true) !== 0x46546c67 ||
    data.getUint32(4, true) !== 2 ||
    data.getUint32(8, true) !== buffer.byteLength
  )
    fail("请选择有效的 glTF 2.0 二进制 GLB 文件");
  const chunks: { type: number; offset: number; size: number }[] = [];
  for (let cursor = 12; cursor < buffer.byteLength;) {
    if (cursor + 8 > buffer.byteLength) fail("GLB 数据块不完整");
    const size = data.getUint32(cursor, true),
      type = data.getUint32(cursor + 4, true);
    cursor += 8;
    if (size % 4 || cursor + size > buffer.byteLength)
      fail("GLB 数据块长度不正确");
    chunks.push({ type, offset: cursor, size });
    cursor += size;
  }
  if (
    !chunks[0] ||
    chunks[0].type !== 0x4e4f534a ||
    chunks[0].size > 2 * 1024 * 1024 ||
    chunks.length > 2 ||
    (chunks[1] && chunks[1].type !== 0x004e4942)
  )
    fail("GLB 场景描述不受支持");
  const json = JSON.parse(
    new TextDecoder().decode(
      new Uint8Array(buffer, chunks[0]!.offset, chunks[0]!.size),
    ),
  );
  if (!json || typeof json !== "object" || json.asset?.version !== "2.0")
    fail("仅支持 glTF 2.0 模型");
  const pending: [unknown, number][] = [[json, 0]];
  while (pending.length) {
    const [value, depth] = pending.pop()!;
    if (depth > 64) fail("模型层级过深");
    if (value && typeof value === "object") {
      if ("uri" in value) fail("请导出纹理和缓冲区内嵌的 GLB，不支持外部资源");
      for (const v of Object.values(value)) pending.push([v, depth + 1]);
    }
  }
  const supported = new Set([
    "KHR_materials_unlit",
    "KHR_materials_clearcoat",
    "KHR_materials_ior",
    "KHR_materials_specular",
    "KHR_materials_sheen",
    "KHR_materials_transmission",
    "KHR_materials_volume",
    "KHR_materials_emissive_strength",
    "KHR_texture_transform",
    "KHR_mesh_quantization",
  ]);
  if ((json.extensionsUsed || []).some((name: string) => !supported.has(name)))
    fail(
      "模型使用了暂不支持的压缩或扩展，请导出普通 GLB（关闭 Draco / Meshopt / KTX2）",
    );
  if ((json.scenes || []).length > 1) fail("请将模型导出为单一场景 GLB");
  const nodes = json.nodes || [],
    parents = new Set<number>();
  if (
    !Array.isArray(nodes) ||
    nodes.length > 1000 ||
    (json.meshes || []).length > 256 ||
    (json.images || []).length > 16
  )
    fail("模型过于复杂，请精简后导入");
  for (const node of nodes)
    for (const child of node.children || []) {
      if (
        !Number.isInteger(child) ||
        child < 0 ||
        child >= nodes.length ||
        parents.has(child)
      )
        fail("模型节点层级无效");
      parents.add(child);
    }
  const visited = new Set<number>();
  const visit = (index: number, depth: number) => {
    if (depth > 64 || visited.has(index)) fail("模型层级循环或过深");
    visited.add(index);
    for (const child of nodes[index].children || []) visit(child, depth + 1);
  };
  nodes.forEach((_: unknown, index: number) => {
    if (!parents.has(index)) visit(index, 0);
  });
  if (visited.size !== nodes.length) fail("模型层级存在循环");
  let count = 0;
  for (const accessor of json.accessors || []) {
    if (
      !Number.isSafeInteger(accessor.count) ||
      accessor.count < 0 ||
      accessor.count > 1500000
    )
      fail("模型顶点数量过多");
    count += accessor.count;
  }
  if (count > 3000000) fail("模型数据量过大，请降低面数");
  const binary = chunks[1];
  for (const view of json.bufferViews || [])
    if (
      !binary ||
      view.buffer !== 0 ||
      !Number.isSafeInteger(view.byteLength) ||
      view.byteLength < 0 ||
      !Number.isSafeInteger(view.byteOffset || 0) ||
      (view.byteOffset || 0) < 0 ||
      (view.byteOffset || 0) + view.byteLength > binary.size
    )
      fail("模型缓冲区越界");
  // Inspect image headers before the browser allocates a decoded texture.
  let pixels = 0;
  for (const image of json.images || []) {
    const view = json.bufferViews?.[image.bufferView];
    if (!view || !binary) fail("模型纹理未内嵌");
    const bytes = new Uint8Array(
      buffer,
      binary!.offset + (view.byteOffset || 0),
      view.byteLength,
    );
    let width = 0,
      height = 0;
    if (
      image.mimeType === "image/png" &&
      bytes.length >= 24 &&
      bytes[0] === 137 &&
      bytes[1] === 80
    ) {
      const imageData = new DataView(
        bytes.buffer,
        bytes.byteOffset,
        bytes.byteLength,
      );
      width = imageData.getUint32(16);
      height = imageData.getUint32(20);
    } else if (
      image.mimeType === "image/jpeg" &&
      bytes[0] === 255 &&
      bytes[1] === 216
    ) {
      for (let at = 2; at + 9 < bytes.length;) {
        if (bytes[at] !== 255) break;
        const marker = bytes[at + 1]!,
          size = bytes[at + 2]! * 256 + bytes[at + 3]!;
        if ([0xc0, 0xc1, 0xc2].includes(marker)) {
          height = bytes[at + 5]! * 256 + bytes[at + 6]!;
          width = bytes[at + 7]! * 256 + bytes[at + 8]!;
          break;
        }
        if (size < 2) break;
        at += size + 2;
      }
    }
    pixels += width * height;
    if (
      !width ||
      !height ||
      width > 4096 ||
      height > 4096 ||
      pixels > 32 * 1024 * 1024
    )
      fail(
        "仅支持内嵌 PNG/JPEG 纹理，单张最大 4096 像素，总计不超过 3200 万像素",
      );
  }
  return json;
}
export function disposeDirectorObject(root: THREE.Object3D) {
  const geometries = new Set<THREE.BufferGeometry>(),
    materials = new Set<THREE.Material>(),
    textures = new Set<THREE.Texture>(),
    images = new Set<ImageBitmap>();
  root.traverse((object) => {
    const mesh = object as THREE.Mesh;
    if (mesh.geometry) geometries.add(mesh.geometry);
    if (mesh.material)
      (Array.isArray(mesh.material) ? mesh.material : [mesh.material]).forEach(
        (material) => materials.add(material),
      );
  });
  for (const material of materials)
    for (const value of Object.values(material))
      if (value instanceof THREE.Texture) textures.add(value);
  textures.forEach((texture) => {
    if (
      typeof ImageBitmap !== "undefined" &&
      texture.image instanceof ImageBitmap
    )
      images.add(texture.image);
    texture.dispose();
  });
  images.forEach((image) => image.close());
  geometries.forEach((geometry) => geometry.dispose());
  materials.forEach((material) => material.dispose());
}
export async function loadDirectorModel(buffer: ArrayBuffer) {
  inspectDirectorGlb(buffer);
  const manager = new THREE.LoadingManager();
  manager.setURLModifier((url) => {
    if (!url.startsWith("blob:")) throw new Error("模型包含外部资源");
    return url;
  });
  const asset = await new GLTFLoader(manager).parseAsync(buffer, "");
  const model = asset.scene;
  try {
    const remove: THREE.Object3D[] = [];
    model.traverse((object) => {
      if ((object as THREE.Light).isLight || (object as THREE.Camera).isCamera)
        remove.push(object);
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh) mesh.castShadow = mesh.receiveShadow = true;
    });
    remove.forEach((item) => item.removeFromParent());
    const bounds = new THREE.Box3().setFromObject(model),
      size = bounds.getSize(new THREE.Vector3());
    if (
      bounds.isEmpty() ||
      ![...bounds.min.toArray(), ...bounds.max.toArray()].every(
        Number.isFinite,
      ) ||
      size.length() < 0.000001
    )
      throw new Error("模型没有可见几何体");
    const normalization = 2 / Math.max(size.x, size.y, size.z);
    const centered = new THREE.Group();
    centered.add(model);
    model.position.sub(
      new THREE.Vector3(
        (bounds.min.x + bounds.max.x) / 2,
        bounds.min.y,
        (bounds.min.z + bounds.max.z) / 2,
      ),
    );
    centered.scale.setScalar(normalization);
    const root = new THREE.Group();
    root.add(centered);
    return root;
  } catch (error) {
    for (const scene of asset.scenes) disposeDirectorObject(scene);
    throw error;
  }
}
