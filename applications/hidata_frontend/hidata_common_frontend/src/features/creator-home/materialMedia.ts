// The site serves reviewed assets from its own /materials/ directory.
const mediaPath = /^\/materials\/(pre|team)\/(originals|previews)\/[a-f0-9]+\.(png|jpg|webp|gif|avif|mp4|webm)$/

export function materialLogicalPath(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined
  return mediaPath.test(value) ? value : undefined
}

export function isMaterialMedia(value: unknown, kind?: 'originals' | 'previews'): boolean {
  const path = materialLogicalPath(value)
  return !!path && (!kind || path.includes(`/${kind}/`))
}

export function materialMediaUrl(value: string): string {
  const path = materialLogicalPath(value)
  if (!path) throw new Error('素材地址无效')
  return path
}

function hasImageSignature(bytes: Uint8Array, contentType: string): boolean {
  const ascii = (start: number, end: number) => String.fromCharCode(...bytes.subarray(start, end))
  if (contentType === 'image/png') {
    return bytes.length >= 8 && bytes.subarray(0, 8).every((value, index) => value === [137, 80, 78, 71, 13, 10, 26, 10][index])
  }
  if (contentType === 'image/jpeg') return bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff
  if (contentType === 'image/webp') return bytes.length >= 12 && ascii(0, 4) === 'RIFF' && ascii(8, 12) === 'WEBP'
  if (contentType === 'image/gif') return bytes.length >= 6 && ['GIF87a', 'GIF89a'].includes(ascii(0, 6))
  if (contentType === 'image/avif') {
    if (bytes.length < 12 || ascii(4, 8) !== 'ftyp') return false
    for (let offset = 8; offset + 4 <= bytes.length; offset += 4) {
      if (['avif', 'avis'].includes(ascii(offset, offset + 4))) return true
    }
  }
  return false
}

async function assertDecodableImage(blob: Blob, contentType: string): Promise<void> {
  const header = new Uint8Array(await blob.slice(0, 32).arrayBuffer())
  if (!hasImageSignature(header, contentType)) throw new Error('素材读取失败：图片内容已损坏，请稍后重试')

  // Signature checks reject mislabeled error pages in every runtime. Browsers
  // additionally decode the full payload so truncated/corrupt images never
  // reach the upload API.
  if (typeof createImageBitmap === 'function') {
    try {
      const bitmap = await createImageBitmap(blob)
      bitmap.close()
    } catch {
      throw new Error('素材读取失败：图片内容已损坏，请稍后重试')
    }
  }
}

export async function fetchMaterialImage(value: string, signal?: AbortSignal): Promise<Blob> {
  if (!materialLogicalPath(value)) throw new Error('素材读取失败：素材地址无效')
  const response = await fetch(value, { credentials: 'omit', signal })
  if (!response.ok) throw new Error(`素材读取失败（HTTP ${response.status}），请稍后重试`)
  const contentType = response.headers.get('content-type')?.split(';', 1)[0].trim().toLowerCase() || ''
  if (!['image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/avif'].includes(contentType)) {
    throw new Error('素材读取失败：响应不是有效图片，请稍后重试')
  }
  const blob = await response.blob()
  if (!blob.size) throw new Error('素材读取失败：图片文件为空，请稍后重试')
  await assertDecodableImage(blob, contentType)
  return blob
}

// Browsers ignore <a download> for cross-origin URLs. Download a CORS-readable
// blob so the existing download action still saves the actual image/video.
export async function downloadMaterial(url: string, filename: string): Promise<void> {
  const response = await fetch(url, { credentials: 'omit', signal: AbortSignal.timeout(120000) })
  if (!response.ok) throw new Error('素材下载失败，请稍后重试')
  const blob = await response.blob()
  if (!blob.size) throw new Error('素材文件为空，请稍后重试')
  const objectUrl = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = objectUrl
  link.download = filename.replace(/[\\/:*?"<>|]/g, '_')
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60000)
}
