import type {
  CanvasEdge,
  CanvasNode
} from '../../../entities/canvas/model/types'

type ReferenceGraphOptions = {
  getNodes: () => CanvasNode[]
  getEdges: () => CanvasEdge[]
}

// Match Array.find's first result even for malformed legacy graphs with duplicate IDs.
export const indexCanvasNodes = (nodes: CanvasNode[]) => {
  const byId = new Map<string, CanvasNode>()
  for (const node of nodes) {
    if (!byId.has(node.id)) byId.set(node.id, node)
  }
  return byId
}

export type UpstreamImageReference = {
  nodeId: string
  url: string
}

export const normalizeCanvasReferences = (
  value: any
): string[] => {
  if (!value) return []
  if (Array.isArray(value)) {
    return value.flatMap(
      normalizeCanvasReferences
    )
  }
  if (typeof value === 'object') {
    return normalizeCanvasReferences(
      value.url
      || value.image_url
      || value.cdn
      || value.outputUrl
      || value.reference_images
    )
  }
  if (typeof value !== 'string') return []
  const trimmed = value.trim()
  return (
    trimmed.startsWith('http://')
    || trimmed.startsWith('https://')
    || trimmed.startsWith('asset://')
    || trimmed.startsWith('/')
    || trimmed.startsWith('data:image/')
    || trimmed.startsWith('blob:')
  )
    ? [trimmed]
    : []
}

export const extractCanvasNodeOutput = (
  node: CanvasNode,
  key: string
) => {
  if (node.type === 'text') {
    return node.outputs[key] ?? node.outputText ?? node.outputs.output ?? node.inputs.prompt
  }
  if (key === 'image_url') {
    return (
      node.outputs.image_url
      || node.outputUrl
      || node.data?.src
    )
  }
  if (key === 'video_url') {
    return (
      node.outputs.video_url
      || node.outputUrl
    )
  }
  if (key === 'audio_url') {
    return (
      node.outputs.audio_url
      || node.outputUrl
    )
  }
  return (
    node.outputs[key]
    || node.outputText
    || node.inputs.prompt
    || node.outputs.output
  )
}

export const createCanvasReferenceGraph = (
  options: ReferenceGraphOptions
) => {
  const collectUpstreamImageReferences = (
    node: CanvasNode
  ): UpstreamImageReference[] => {
    const references: UpstreamImageReference[] = []
    options.getEdges()
      .filter((edge) => (
        edge.target === node.id
        && (
          edge.targetInput === 'reference_images'
          || edge.targetInput === 'image'
          || edge.targetInput === 'images'
          || edge.targetInput === 'image_url'
          || (
            (node.type === 'image' || node.type === 'video' || node.type === 'text' || node.type === 'scene3d')
            && (
              !edge.targetInput
              || edge.targetInput === 'input'
            )
          )
        )
      ))
      .forEach((edge) => {
        const source = options.getNodes().find(
          (item) => item.id === edge.source
        )
        if (!source || source.type !== 'image') return
        const primaryOutput = normalizeCanvasReferences(
          source.outputUrl
          || source.outputs.image_url
          || source.outputs.cdn
          || source.outputs.outputUrl
        )
        const connectedOutput = normalizeCanvasReferences(
          extractCanvasNodeOutput(
            source,
            edge.sourceOutput
          )
        )
        const outputUrls = primaryOutput.length
          ? primaryOutput
          : connectedOutput
        references.push(
          ...outputUrls.map((url) => ({
            nodeId: source.id,
            url
          }))
        )
      })
    return Array.from(
      new Map(
        references.map(
          (item) => [item.url, item]
        )
      ).values()
    )
  }

  const collectUpstreamImageUrls = (
    node: CanvasNode
  ) => collectUpstreamImageReferences(node)
    .map((item) => item.url)

  const normalizeEdges = (
    normalizeTargetInput: (
      source: CanvasNode,
      target: CanvasNode,
      targetInput: string
    ) => string
  ) => {
    const edges = options.getEdges()
    if (!edges.length) return []
    const nodesById = indexCanvasNodes(options.getNodes())
    return edges.map(edge => {
      const source = nodesById.get(edge.source)
      const target = nodesById.get(edge.target)
      if (!source || !target) return edge
      return {
        ...edge,
        targetInput: normalizeTargetInput(source, target, edge.targetInput)
      }
    })
  }

  return {
    normalizeReferences: normalizeCanvasReferences,
    extractNodeOutput: extractCanvasNodeOutput,
    collectUpstreamImageReferences,
    collectUpstreamImageUrls,
    normalizeEdges
  }
}
