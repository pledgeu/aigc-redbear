import * as THREE from 'three'
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js'

type TextureImage = {
  data?: ArrayLike<number>
  width?: number
  height?: number
}

const byte = (value: number, scale: number) => Math.round(
  THREE.MathUtils.clamp(Number.isFinite(value) ? value * scale : 0, 0, 255)
)

/**
 * GLTFExporter can encode a DataTexture on its own, but its metallic/roughness
 * packing path passes the texture image to drawImage(). Raw DataTexture pixel
 * objects are not CanvasImageSource values, so normalize them before export.
 */
const dataTextureToCanvas = (source: THREE.DataTexture): THREE.CanvasTexture => {
  const image = source.image as TextureImage
  const width = Number(image.width)
  const height = Number(image.height)
  const values = image.data
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1 || !values || values.length !== width * height * 4) {
    throw new Error(`纹理“${source.name || '未命名纹理'}”的像素数据不完整`)
  }

  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext('2d')
  if (!context) throw new Error('浏览器无法创建纹理导出画布')
  const pixels = context.createImageData(width, height)
  const scale = image.data instanceof Float32Array ? 255 : 1
  for (let index = 0; index < values.length; index++) pixels.data[index] = byte(Number(values[index]), scale)
  context.putImageData(pixels, 0, 0)

  const texture = new THREE.CanvasTexture(
    canvas,
    source.mapping === THREE.UVMapping ? source.mapping : THREE.UVMapping,
    source.wrapS,
    source.wrapT,
    source.magFilter,
    source.minFilter,
    THREE.RGBAFormat,
    THREE.UnsignedByteType,
    source.anisotropy,
  )
  texture.name = source.name
  texture.channel = source.channel
  texture.offset.copy(source.offset)
  texture.repeat.copy(source.repeat)
  texture.center.copy(source.center)
  texture.rotation = source.rotation
  texture.matrixAutoUpdate = source.matrixAutoUpdate
  texture.matrix.copy(source.matrix)
  texture.generateMipmaps = source.generateMipmaps
  texture.premultiplyAlpha = source.premultiplyAlpha
  texture.flipY = source.flipY
  texture.unpackAlignment = source.unpackAlignment
  texture.colorSpace = source.colorSpace
  texture.needsUpdate = true
  return texture
}

const cloneForExport = (source: THREE.Group) => {
  const root = source.clone(true)
  const materials = new Map<THREE.Material, THREE.Material>()
  const textures = new Map<THREE.Texture, THREE.Texture>()
  const disposableMaterials = new Set<THREE.Material>()
  const disposableTextures = new Set<THREE.Texture>()

  const exportTexture = (texture: THREE.Texture) => {
    const cached = textures.get(texture)
    if (cached) return cached
    const normalized = texture instanceof THREE.DataTexture
      ? dataTextureToCanvas(texture)
      : texture
    textures.set(texture, normalized)
    if (normalized !== texture) disposableTextures.add(normalized)
    return normalized
  }

  const exportMaterial = (material: THREE.Material) => {
    const cached = materials.get(material)
    if (cached) return cached
    const cloned = material.clone()
    materials.set(material, cloned)
    disposableMaterials.add(cloned)
    const values = cloned as unknown as Record<string, unknown>
    for (const key of Object.keys(values)) {
      const value = values[key]
      if (value instanceof THREE.Texture) values[key] = exportTexture(value)
    }
    return cloned
  }

  root.traverse(object => {
    if (!(object instanceof THREE.Mesh)) return
    object.material = Array.isArray(object.material)
      ? object.material.map(exportMaterial)
      : exportMaterial(object.material)
  })

  return {
    root,
    dispose: () => {
      disposableMaterials.forEach(material => material.dispose())
      disposableTextures.forEach(texture => texture.dispose())
    },
  }
}

export const exportScene3DGlb = async (
  model: THREE.Group,
  animations: THREE.AnimationClip[],
): Promise<ArrayBuffer> => {
  const prepared = cloneForExport(model)
  prepared.root.animations = animations
  try {
    const result = await new GLTFExporter().parseAsync(prepared.root, {
      binary: true,
      animations,
    })
    if (!(result instanceof ArrayBuffer) || result.byteLength < 20) throw new Error('导出器没有生成有效的 GLB 文件')
    const magic = new TextDecoder().decode(new Uint8Array(result, 0, 4))
    if (magic !== 'glTF') throw new Error('导出结果不是有效的 GLB 文件')
    return result
  } finally {
    prepared.dispose()
  }
}
