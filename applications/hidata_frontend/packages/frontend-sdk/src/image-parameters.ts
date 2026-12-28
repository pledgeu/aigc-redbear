type ImageCapabilities = {
  sizes?: string[] | null
  resolutions?: string[] | null
}

// HiSpeed uses size for aspect ratios on Seedream, pixel dimensions on some
// GPT models and resolution tiers on Gemini. Only one control owns that field.
export const imageSizeIsRatio = (caps: ImageCapabilities) =>
  Boolean(caps.sizes?.some(size => size.includes(':')))

export function imageResolutionChoices(caps: ImageCapabilities) {
  if (caps.resolutions?.length) return caps.resolutions
  return imageSizeIsRatio(caps) ? [] : caps.sizes || []
}
