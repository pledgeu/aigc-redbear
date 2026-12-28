import type { CanvasNode } from '../../../entities/canvas/model/types'
import { getNodeOutputUrl } from './media-presentation'
import { normalizeCanvasReferences } from './reference-graph'

const legacyImageInputs = ['image', 'images', 'image_url', 'reference_image_roles']

export const imageInputReferences = (inputs: Record<string, any>): string[] => (
  normalizeCanvasReferences('reference_images' in inputs
    ? inputs.reference_images
    : legacyImageInputs.map((key) => inputs[key]))
)

// Emit one authoritative list, including an empty list after references are
// removed. Legacy aliases must not silently add the previous displayed image.
export const buildImageReferenceInputs = (
  inputs: Record<string, any>, references: string[]
) => ({
  ...Object.fromEntries(Object.entries(inputs).filter(([key]) => !legacyImageInputs.includes(key))),
  reference_images: [...new Set(references)]
})

// A manually selected file replaces this node's source, including a pinned
// skill source. Other explicitly selected reference images remain selected.
// Also called when a local preview receives its durable upload URL.
export const replaceImageSourceReferences = (node: CanvasNode, nextUrl: string, manualReplacement = false) => {
  if (node.type !== 'image') return
  const previousUrls = new Set(normalizeCanvasReferences([
    getNodeOutputUrl(node), node.data?.src,
    ...(manualReplacement ? [node.data?.skillSourceReference?.url] : [])
  ]))
  const replaceUrl = (url: string) => previousUrls.has(url) ? nextUrl : url
  // The old execution cache can still point at A after the visible result has
  // become A'. A manual replacement starts from B; graph/manual selections
  // are resolved separately and must not be reconstructed from that cache.
  node.inputs = buildImageReferenceInputs(node.inputs, manualReplacement
    ? [nextUrl]
    : imageInputReferences(node.inputs).map(replaceUrl))
  const data = { ...node.data }
  for (const key of ['manualReferenceAssets', 'homeReferenceAssets']) {
    if (Array.isArray(data[key])) {
      data[key] = data[key].map((item: any) => (previousUrls.has(item?.url)
        || (manualReplacement && item?.nodeId === node.id))
        ? { ...item, url: nextUrl, previewUrl: nextUrl }
        : item)
    }
  }
  if (previousUrls.has(data.skillSourceReference?.url)) {
    data.skillSourceReference = { ...data.skillSourceReference, url: nextUrl }
  }
  if (manualReplacement) {
    delete data.generatedInPlace
    delete data.generatedFrom
  }
  node.data = data
}
