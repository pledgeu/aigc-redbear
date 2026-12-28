import type { CanvasNode, CanvasNodeType, CanvasRunNodeResult } from '../../../entities/canvas/model/types.ts'
import { getCanvasResultImageOutputs, getCanvasResultOutputText, getCanvasResultOutputUrl } from './generation-result.ts'
import { getNodeOutputUrl } from './media-presentation.ts'
import {
  getMediaGenerationVersionKeys, getMediaGenerationVersions,
  mediaGenerationVersionDataKeys, getMediaGenerationVersionData
} from './media-versions.ts'
import type { ImageGenerationVersion, MediaGenerationVersion } from './media-versions.ts'
import { canvasReferenceInputDataKeys, replaceSubmissionLifecycle } from './submission-intent.ts'

export type CanvasGenerationResultOptions = {
  createId: (prefix: string) => string
  graph: {
    sizeOf: (node: CanvasNode) => { width: number; height: number }
    createNode: (type: CanvasNodeType, x: number, y: number, extra: Partial<CanvasNode>) => CanvasNode
    appendResult: (source: CanvasNode, result: CanvasNode) => void
    outgoingTargets: (nodeId: string) => string[]
    propagate: (nodeId: string) => void
  }
  editor: {
    isSelected: (nodeId: string) => boolean
    selectResult: (node: CanvasNode, outputText: string) => void
    refresh: (node: CanvasNode, outputText: string) => void
    setTextPrompt: (node: CanvasNode, text: string) => void
  }
  lockOutsideMask: (node: CanvasNode, outputUrl: string) => void | Promise<void>
  saveLocalState: () => unknown
}

/** Applies delivered results to the existing graph and coordinates dependent UI updates. */
export const createCanvasGenerationResults = (options: CanvasGenerationResultOptions) => {
  const { createId } = options
  const { createNode } = options.graph

  const createResultNode = (source: CanvasNode, result: CanvasRunNodeResult, pending = false) => {
    const generationPrompt = String(source.data?.generationPrompt ?? result.prompt ?? source.inputs.prompt ?? '')
    const sourceSize = options.graph.sizeOf(source)
    const imageResults = source.type === 'image'
      ? getCanvasResultImageOutputs(result)
      : []
    const outputUrl = imageResults[0]?.url || getCanvasResultOutputUrl(result)
    const outputText = getCanvasResultOutputText(result, source.inputs.prompt || '')
    const keepResultSelected = options.editor.isSelected(source.id)
    const actualCreditCost = Number(
      result?.credit_cost
      ?? result?.outputs?.credit_cost
    )
    const resultFileSize = Number(result?.file_size ?? result?.outputs?.file_size ?? 0)
    const resultCreatedAt = String(result?.created_at ?? result?.outputs?.created_at ?? new Date().toISOString())
    const resultFileName = String(result?.file_name ?? result?.outputs?.file_name ?? '')
    const imageVersion = source.type === 'image' && outputUrl
      ? {
          id: createId('image-version'),
          url: outputUrl,
          prompt: generationPrompt,
          taskId: String(result?.task_id || result?.outputs?.task_id || ''),
          createdAt: Date.now(),
          outputs: { ...(result?.outputs || {}) },
          config: { ...(source.config || {}) },
          data: {}
        } satisfies ImageGenerationVersion
      : null
    const newNode = createNode(source.type, source.x + sourceSize.width + 120, source.y, {
      id: createId(`${source.type}-result`),
      name: source.type === 'image' ? 'Image' : source.type === 'video' ? 'Video' : source.name,
      inputs: { ...source.inputs, prompt: (source.type === 'text' || source.type === 'scene3d') ? '' : generationPrompt },
      outputs: imageVersion?.outputs || result?.outputs || {},
      config: { ...source.config },
      outputUrl,
      outputText,
      taskId: result?.task_id || result?.outputs?.task_id,
      status: (result?.status || 'succeeded') as CanvasNode['status'],
      error: result?.error,
      data: {
        ...(pending ? JSON.parse(JSON.stringify(Object.fromEntries(
          canvasReferenceInputDataKeys.filter(key => source.data?.[key] !== undefined)
            .map(key => [key, source.data![key]])
        ))) : {}),
        ...(outputUrl ? { src: outputUrl } : {}),
        ...(resultFileName ? { fileName: resultFileName } : {}),
        ...(resultFileSize > 0 ? { fileSize: resultFileSize } : {}),
        createdAt: resultCreatedAt,
        generatedFrom: source.id,
        ...(source.data?.cameraMotion ? { cameraMotion: JSON.parse(JSON.stringify(source.data.cameraMotion)) } : {}),
        ...((source.type === 'text' || source.type === 'scene3d') ? { promptDraft: '', generationPrompt: source.inputs.prompt || '' } : {}),
        ...(Number.isFinite(actualCreditCost) && actualCreditCost >= 0
          ? { actualCreditCost }
          : {}),
        ...(imageVersion ? {
          imageGenerationVersions: [imageVersion],
          activeImageGenerationVersionId: imageVersion.id,
          generatedAt: imageVersion.createdAt
        } : {})
      }
    })
    if ((newNode.type === 'text' || newNode.type === 'scene3d') && outputText) {
      options.editor.setTextPrompt(newNode, outputText)
    }
    if (pending) replaceSubmissionLifecycle(newNode, source)
    options.graph.appendResult(source, newNode)
    if (keepResultSelected) options.editor.selectResult(newNode, outputText)
    options.saveLocalState()
    return newNode
  }

  const applyGeneratedResultToNode = async (node: CanvasNode, result: CanvasRunNodeResult) => {
    const generationPrompt = String(node.data?.generationPrompt ?? result.prompt ?? node.inputs.prompt ?? '')
    const previousOutputUrl = getNodeOutputUrl(node)
    const imageResults = node.type === 'image'
      ? getCanvasResultImageOutputs(result)
      : []
    const outputUrl = imageResults[0]?.url || getCanvasResultOutputUrl(result)
    const outputText = getCanvasResultOutputText(result, node.inputs.prompt)
    const previousMediaVersions = (
      node.type === 'image'
      || node.type === 'video'
    )
      ? getMediaGenerationVersions(node)
      : []
    const shouldLockOutsideMask = Boolean(
      node.type === 'image'
      && (node.data?.inpaint?.lockOutsideMask || node.data?.outpaintCanvas?.lockOriginalPixels)
      && !node.data?.serverProcessed
      && !result.outputs?.image_tool_metadata
      && outputUrl
    )
    node.status = result.status === 'failed' ? 'failed' : 'succeeded'
    node.outputs = imageResults[0]
      ? {
          ...imageResults[0].output,
          image_url: imageResults[0].output.image_url || imageResults[0].url
        }
      : result.outputs || {}
    const toolMetadata = result.outputs?.image_tool_metadata
    if (toolMetadata) {
      node.data = { ...(node.data || {}), processingKind: 'ai', serverProcessed: true,
        specializedModel: toolMetadata.model, providerElapsedMs: toolMetadata.elapsed_ms,
        targetResolution: toolMetadata.target_resolution,
        originalWidth: toolMetadata.original_width, originalHeight: toolMetadata.original_height,
        sourceFidelityRefined: toolMetadata.source_fidelity_refined }
      if (toolMetadata.target_resolution) node.config.resolution = toolMetadata.target_resolution
    }
    node.error = result.error
    node.taskId = result.task_id || result.outputs?.task_id
    node.outputUrl = outputUrl
    node.outputText = outputText
    const actualCreditCost = Number(
      result?.credit_cost
      ?? result?.outputs?.credit_cost
    )
    const resultFileSize = Number(result?.file_size ?? result?.outputs?.file_size ?? 0)
    const resultCreatedAt = String(result?.created_at ?? result?.outputs?.created_at ?? new Date().toISOString())
    const resultFileName = String(result?.file_name ?? result?.outputs?.file_name ?? '')
    if (Number.isFinite(actualCreditCost) && actualCreditCost >= 0) {
      node.data = {
        ...(node.data || {}),
        actualCreditCost
      }
    }
    if ((node.type === 'image' || node.type === 'video') && outputUrl) {
      if (outputUrl !== previousOutputUrl) {
        const staleMediaKeys = node.type === 'video'
          ? mediaGenerationVersionDataKeys
          : [
              'mediaWidth',
              'mediaHeight',
              'mediaAspectRatio'
            ]
        node.data = Object.fromEntries(
          Object.entries(node.data || {}).filter(
            ([key]) => !staleMediaKeys.includes(key)
          )
        )
      }
      node.data = {
        ...(node.data || {}),
        src: outputUrl,
        generatedInPlace: true,
        ...(resultFileName ? { fileName: resultFileName } : {}),
        ...(resultFileSize > 0 ? { fileSize: resultFileSize } : {}),
        createdAt: resultCreatedAt
      }
    }
    if (node.type === 'image' && imageResults.length) {
      const taskId = String(
        result?.task_id || result?.outputs?.task_id || ''
      )
      const generatedAt = Date.now()
      const currentUrls = new Set(imageResults.map((media) => media.url))
      const hasCompleteImageList = Array.isArray(result?.outputs?.images) && result.outputs.images.length > 0
      const imageGenerationVersions = previousMediaVersions.filter((version) =>
        !hasCompleteImageList || !taskId || version.taskId !== taskId || currentUrls.has(version.url)
      )
      const generatedVersions = imageResults.map((media, index) => {
        const duplicateIndex = imageGenerationVersions.findIndex(
          (version) => version.url === media.url
        )
        const duplicate = duplicateIndex >= 0
          ? imageGenerationVersions[duplicateIndex]
          : undefined
        const version: ImageGenerationVersion = {
          id: duplicate?.id || createId('image-version'),
          url: media.url,
          prompt: generationPrompt || duplicate?.prompt || '',
          taskId,
          createdAt: duplicate?.createdAt || generatedAt + index,
          outputs: {
            ...media.output,
            image_url: media.output.image_url || media.url
          },
          config: { ...(node.config || {}) },
          data: getMediaGenerationVersionData(node)
        }
        if (duplicateIndex >= 0) {
          imageGenerationVersions.splice(duplicateIndex, 1, version)
        } else {
          imageGenerationVersions.push(version)
        }
        return version
      })
      const activeImageVersion = generatedVersions.find(
        (version) => version.url === outputUrl
      ) || generatedVersions[0]
      node.data = {
        ...(node.data || {}),
        imageGenerationVersions,
        activeImageGenerationVersionId: activeImageVersion.id,
        imageVersionSelectionLocked: false,
        generatedAt: activeImageVersion.createdAt
      }
    } else if (node.type === 'video' && outputUrl) {
      const taskId = String(
        result?.task_id || result?.outputs?.task_id || ''
      )
      const duplicate = previousMediaVersions.find(
        (version) => (
          version.url === outputUrl
          || (taskId && version.taskId === taskId)
        )
      )
      const mediaVersion: MediaGenerationVersion = {
        id: duplicate?.id || createId(`${node.type}-version`),
        url: outputUrl,
        prompt: generationPrompt || duplicate?.prompt || '',
        taskId,
        createdAt: duplicate?.createdAt || Date.now(),
        outputs: { ...(result?.outputs || {}) },
        config: { ...(node.config || {}) },
        data: getMediaGenerationVersionData(node)
      }
      const mediaGenerationVersions = duplicate
        ? previousMediaVersions.map((version) => (
            version.id === duplicate.id
              ? mediaVersion
              : version
          ))
        : [...previousMediaVersions, mediaVersion]
      const keys = getMediaGenerationVersionKeys(node)
      node.data = {
        ...(node.data || {}),
        [keys.versions]: mediaGenerationVersions,
        [keys.active]: mediaVersion.id,
        [keys.locked]: false,
        generatedAt: mediaVersion.createdAt
      }
    }
    if (shouldLockOutsideMask) {
      await options.lockOutsideMask(node, outputUrl)
    }
    if ((node.type === 'text' || node.type === 'scene3d') && outputText) {
      options.editor.setTextPrompt(node, outputText)
    }
    if (options.editor.isSelected(node.id)) options.editor.refresh(node, outputText)
    if ((outputUrl || ((node.type === 'text' || node.type === 'scene3d') && outputText)) && !shouldLockOutsideMask) {
      [...new Set(options.graph.outgoingTargets(node.id))].forEach(options.graph.propagate)
    }
  }

  return {
    createGeneratedResultNode: (source: CanvasNode, result: CanvasRunNodeResult) => createResultNode(source, result),
    // Persist the delivery destination before submitting. Both server recovery
    // and foreground delivery must write to this same node, leaving uploads intact.
    createPendingResultNode: (source: CanvasNode) => createResultNode(source, { status: 'running' }, true),
    applyGeneratedResultToNode
  }
}
