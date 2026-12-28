import { isHubSeedance25 } from '../../../shared/lib/hub-model.ts'

type Reference = { nodeId: string; url: string }
type Source = { id: string; url: string; duration: unknown }

export const videoReferenceSeconds = (
  modelCode: string | undefined,
  includesVideoReferences: boolean,
  references: Reference[],
  sources: Source[],
): number | undefined => {
  if (!includesVideoReferences) return undefined
  const hubSeedance = isHubSeedance25(modelCode)
  if (!hubSeedance && modelCode !== 'alibailian-happywan' && modelCode !== 'alibailian-happywan-prime') return undefined
  const seen = new Set<string>()
  let total = 0
  for (const reference of references) {
    if (seen.has(reference.url)) continue
    seen.add(reference.url)
    const source = sources.find(item => (
      (reference.nodeId && item.id === reference.nodeId) || item.url === reference.url
    ))
    const seconds = Number(source?.duration)
    if (Number.isFinite(seconds) && seconds > 0) total += seconds
    // RedBear Hub reserves the entire 30-second allowance if any clip lacks metadata.
    else if (hubSeedance) return 30
  }
  return total
}

// Kept for the existing HappyWan release verification script.
export const happywanReferenceSeconds = videoReferenceSeconds
