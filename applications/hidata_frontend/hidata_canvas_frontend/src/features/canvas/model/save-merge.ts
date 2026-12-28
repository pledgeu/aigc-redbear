/** Compare against the acknowledged graph, never infer deletion from a stale full snapshot. */
export type SaveGraph = {
  title: string
  nodes: Array<{ id: string; [key: string]: any }>
  edges: Array<{ id: string; source: string; target: string; [key: string]: any }>
  viewport: { zoom: number; panX: number; panY: number }
}
export type NodeSaveTokens = { token: string; groups: Record<string, string> }
export type SaveBaseline = { version: 1; nodes: Record<string, string>; edges: Record<string, string>; title: string; viewport: string;
  revision?: number
  fields?: Record<string, Record<string, string>>; serverNodes?: Record<string, NodeSaveTokens>; epoch?: string; titleToken?: string }
export const NODE_GROUPS = ['position', 'prompt', 'config', 'presentation', 'media'] as const
const editorData = new Set(['promptDraft', 'imageLayout', 'groupId', 'groupName'])
const promptFields = ['inputs', 'reference_images', 'reference_image_roles']
const configFields = ['config', 'model', 'ratio', 'resolution', 'duration', 'frame_rate', 'generate_audio', 'imageSize', 'videoModel', 'generation_mode', 'image_mode', 'imageEditMode']
const presentationFields = ['name', 'title', 'inputPorts', 'outputPorts', 'input_ports', 'output_ports']
const editorFields = new Set(['id', 'x', 'y', 'data', ...promptFields, ...configFields, ...presentationFields])
export const nodeGroups = (node: SaveGraph['nodes'][number]): Record<string, Record<string, any>> => {
  const data = node.data || {}
  const pick = (value: Record<string, any>, keys: string[]) => Object.fromEntries(keys.filter(key => value[key] !== undefined).map(key => [key, value[key]]))
  return {
    position: pick(node, ['x', 'y']),
    prompt: { ...pick(node, promptFields), inputs: node.inputs || {}, data: pick(data, ['promptDraft']) },
    config: { ...pick(node, configFields), config: node.config || {} },
    presentation: { ...pick(node, presentationFields), data: pick(data, ['imageLayout', 'groupId', 'groupName']) },
    media: { ...Object.fromEntries(Object.entries(node).filter(([key]) => !editorFields.has(key))),
      data: Object.fromEntries(Object.entries(data).filter(([key]) => !editorData.has(key))) }
  }
}
const joinGroups = (id: string, groups: ReturnType<typeof nodeGroups>) => {
  const node: SaveGraph['nodes'][number] = { id, data: {} }
  Object.values(groups).forEach(({ data, ...fields }) => { Object.assign(node, fields); Object.assign(node.data, data || {}) })
  return node
}
export type SaveDelta = {
  upsert_nodes: string[]; delete_nodes: string[]
  upsert_edges: string[]; delete_edges: string[]
  title_changed: boolean; viewport_changed: boolean
}

const canonical = (value: unknown) => JSON.stringify(value, (_key, item) => (
  item && typeof item === 'object' && !Array.isArray(item)
    ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item
))
// Keep one server-confirmed graph in this editor only. A restored draft,
// another revision, or even a change in stacking order needs a full save.
export const createViewSaveGuard = () => {
  let confirmed: { key: string; base: SaveBaseline; revision: number; graph: string } | undefined
  const content = (graph: SaveGraph) => JSON.stringify([graph.nodes, graph.edges])
  return {
    accept(key: string, base: SaveBaseline, graph: SaveGraph, supported?: boolean) {
      confirmed = supported === true && base.revision
        ? { key, base, revision: base.revision, graph: content(graph) } : undefined
    },
    capture(key: string, base: SaveBaseline | null, graph: SaveGraph) {
      if (!confirmed || !base || confirmed.key !== key || confirmed.base !== base || base.revision !== confirmed.revision
        || confirmed.graph !== content(graph)) return null
      // Only a successful receipt can renew the capability. A lost response
      // or a backend rollback falls back to the usual revision-guarded save.
      confirmed = undefined
      return { ...base, title: graph.title, viewport: canonical(graph.viewport) }
    }
  }
}

const encoder = new TextEncoder()
const digest = async (value: string) => Array.from(new Uint8Array(
  await crypto.subtle.digest('SHA-256', encoder.encode(value))
), byte => byte.toString(16).padStart(2, '0')).join('')

// Submit at most 32 nodes (six digests each) or 32 edges at a time. A single
// unbounded Promise.all used to queue 50,000 WebCrypto calls before yielding.
const mapBatches = async <T, R>(items: T[], map: (item: T) => Promise<R>): Promise<R[]> => {
  const results: R[] = []
  for (let start = 0; start < items.length; start += 32) {
    results.push(...await Promise.all(items.slice(start, start + 32).map(map)))
  }
  return results
}

export const fingerprintGraph = async (graph: SaveGraph, server?: { revision?: number; save_tokens?: Record<string, NodeSaveTokens>; save_epoch?: string; title_token?: string }): Promise<SaveBaseline> => {
  // Nodes come from the persisted snapshot. Detach the editor's live edges
  // before the first await so dragging or reconnecting cannot skew a guard.
  const edges = graph.edges.map(edge => ({ ...edge }))
  const viewport = canonical(graph.viewport)
  const title = graph.title
  // Empty fields, presentation and model settings repeat across many nodes.
  // Keep only a small per-capture cache and never share it between editors.
  const cache = new Map<string, Promise<string>>()
  const hash = (value: unknown) => {
    const serialized = canonical(value)
    const cached = cache.get(serialized)
    if (cached) return cached
    const pending = digest(serialized)
    if (cache.size < 512 && serialized.length <= 256) cache.set(serialized, pending)
    return pending
  }
  const rows = await mapBatches(graph.nodes, async node => {
    const [nodeHash, groups] = await Promise.all([
      hash(node),
      Promise.all(Object.entries(nodeGroups(node)).map(async ([key, value]) => [key, await hash(value)]))
    ])
    return { id: node.id, fields: Object.fromEntries(groups), digest: nodeHash }
  })
  return {
    ...(server?.revision ? { revision: server.revision } : {}),
    ...(server?.save_tokens ? { serverNodes: server.save_tokens, epoch: server.save_epoch || '0', titleToken: server.title_token } : {}),
    fields: Object.fromEntries(rows.map(row => [row.id, row.fields])),
    version: 1,
    nodes: Object.fromEntries(rows.map(row => [row.id, row.digest])),
    edges: Object.fromEntries(await mapBatches(edges, async edge => [edge.id, await hash(edge)])),
    title,
    viewport
  }
}

export const readSaveBaseline = (value: unknown): SaveBaseline | null => {
  const baseline = value as SaveBaseline | null
  if (!baseline || baseline.version !== 1 || typeof baseline.title !== 'string' || typeof baseline.viewport !== 'string') return null
  if (baseline.revision !== undefined && (!Number.isSafeInteger(baseline.revision) || baseline.revision < 1)) return null
  for (const entries of [baseline.nodes, baseline.edges]) {
    if (!entries || typeof entries !== 'object' || Array.isArray(entries)
      || !Object.values(entries).every(hash => typeof hash === 'string' && /^[a-f0-9]{64}$/.test(hash))) return null
  }
  const hashes = (value: unknown) => !!value && typeof value === 'object' && !Array.isArray(value)
    && Object.values(value).every(hash => typeof hash === 'string' && /^[a-f0-9]{64}$/.test(hash))
  if (baseline.fields && (!Object.values(baseline.fields).every(hashes) || Array.isArray(baseline.fields))) return null
  if (baseline.serverNodes && (Array.isArray(baseline.serverNodes) || !Object.values(baseline.serverNodes).every(node =>
    node && typeof node.token === 'string' && node.groups && typeof node.groups === 'object'
      && Object.values(node.groups).every(value => typeof value === 'string')))) return null
  if (baseline.epoch !== undefined && typeof baseline.epoch !== 'string') return null
  return baseline
}

export const buildSaveDelta = (base: SaveBaseline | null, current: SaveBaseline): SaveDelta => ({
  upsert_nodes: Object.keys(current.nodes).filter(id => current.nodes[id] !== base?.nodes[id]),
  delete_nodes: Object.keys(base?.nodes || {}).filter(id => !(id in current.nodes)),
  upsert_edges: Object.keys(current.edges).filter(id => current.edges[id] !== base?.edges[id]),
  delete_edges: Object.keys(base?.edges || {}).filter(id => !(id in current.edges)),
  title_changed: !base || base.title !== current.title,
  viewport_changed: !base || base.viewport !== current.viewport
})

// A terminal GET persists runtime metadata before the editor saves its local
// presentation. Only the very same task AND result may converge automatically.
const sameCompletion = (left: SaveGraph['nodes'][number], right: SaveGraph['nodes'][number]) => {
  const task = (node: typeof left) => String(node.taskId || node.outputs?.task_id || '')
  if (!task(left) || task(left) !== task(right) || left.status !== right.status || left.type !== right.type) return false
  if (left.status === 'failed') return left.error === right.error
  const result = (node: typeof left) => node.outputUrl || node.outputText || node.outputs?.public_url
  return left.status === 'succeeded' && Boolean(result(left)) && result(left) === result(right)
    && !left.data?.uploadPending && !right.data?.uploadPending
}

/** Check the same field groups that mergeSaveGraphs will replace. */
export const hasCanvasWriteConflict = (
  base: SaveBaseline | null, current: SaveBaseline, remote: SaveBaseline,
  localGraph: SaveGraph, remoteGraph: SaveGraph
) => {
  const divergent = (before?: string, left?: string, right?: string) =>
    left !== right && left !== before && right !== before
  if (divergent(base?.title, current.title, remote.title)) return true
  const delta = buildSaveDelta(base, current)
  for (const id of [...delta.upsert_edges, ...delta.delete_edges]) {
    if (divergent(base?.edges[id], current.edges[id], remote.edges[id])) return true
  }
  const localNodes = new Map(localGraph.nodes.map(node => [node.id, node]))
  const remoteNodes = new Map(remoteGraph.nodes.map(node => [node.id, node]))
  for (const id of [...delta.upsert_nodes, ...delta.delete_nodes]) {
    if (!divergent(base?.nodes[id], current.nodes[id], remote.nodes[id])) continue
    const left = localNodes.get(id), right = remoteNodes.get(id)
    if (!left || !right || !base?.fields?.[id]) return true
    for (const group of NODE_GROUPS) {
      if (!divergent(base.fields[id][group], current.fields?.[id]?.[group], remote.fields?.[id]?.[group])) continue
      if (group !== 'media' || (!sameCompletion(left, right) && !isTaskReceipt(left, right))) return true
    }
  }
  // Merging an edge creation and an endpoint deletion would drop that edge.
  const endpointMissing = (edge: SaveGraph['edges'][number], other: SaveBaseline) =>
    [edge.source, edge.target].some(id => base?.nodes[id] && !other.nodes[id])
  return localGraph.edges.some(edge => current.edges[edge.id] !== base?.edges[edge.id] && endpointMissing(edge, remote))
    || remoteGraph.edges.some(edge => remote.edges[edge.id] !== base?.edges[edge.id] && endpointMissing(edge, current))
}

// A lost POST response can be followed by a save conflict with our own
// receipt. Only the exact same running request may adopt this task.
const isTaskReceipt = (local: SaveGraph['nodes'][number], remote: SaveGraph['nodes'][number]) => {
  const key = local.data?.generationRequestKey
  const task = remote.taskId || remote.outputs?.task_id
  const known = local.taskId || local.outputs?.task_id
  return Boolean(key && key === remote.data?.generationRequestKey && task && (!known || known === task)
    && local.status === 'running' && local.type === remote.type
    && ['running', 'succeeded', 'failed'].includes(remote.status)
    && !local.data?.uploadPending && !remote.data?.uploadPending)
}

export const buildSaveGuard = (base: SaveBaseline | null, current: SaveBaseline) => {
  const delta = buildSaveDelta(base, current)
  const affected = [...delta.upsert_nodes, ...delta.delete_nodes]
  return { epoch: base?.epoch || '0', title_token: base?.titleToken || '',
    nodes: Object.fromEntries(affected.filter(id => base?.serverNodes?.[id]).map(id => [id, base!.serverNodes![id]!])),
    changed_groups: Object.fromEntries(delta.upsert_nodes.map(id => [id, NODE_GROUPS.filter(key =>
      !base?.fields?.[id] || base.fields[id][key] !== current.fields?.[id]?.[key])])) }
}

/** An HTTP response must not grant stale, still-unsent edits fresh write tokens. */
export const retainConcurrentGuards = (remote: SaveBaseline, original: SaveBaseline | null, submitted: SaveBaseline | null, current: SaveBaseline): SaveBaseline => {
  const result: SaveBaseline = { ...remote, serverNodes: structuredClone(remote.serverNodes || {}) }
  const pending = buildSaveDelta(submitted, current)
  for (const id of [...pending.upsert_nodes, ...pending.delete_nodes]) {
    const previous = original?.serverNodes?.[id]
    const received = result.serverNodes![id]
    if (!received) continue
    if (pending.delete_nodes.includes(id) && submitted?.nodes[id] !== remote.nodes[id]) received.token = previous?.token || ''
    // Polling can deliver the same result while a save is in flight. Once
    // local and remote agree, keeping the old guard creates a false conflict
    // on the next generation; only divergent unsent edits retain old guards.
    for (const group of NODE_GROUPS) {
      if (submitted?.fields?.[id]?.[group] !== current.fields?.[id]?.[group]
        && submitted?.fields?.[id]?.[group] !== remote.fields?.[id]?.[group]
        && current.fields?.[id]?.[group] !== remote.fields?.[id]?.[group]) received.groups[group] = previous?.groups[group] || ''
    }
  }
  if (pending.title_changed && submitted?.title !== remote.title && current.title !== remote.title) result.titleToken = original?.titleToken
  return result
}

/** Local changed nodes win conflicts; untouched nodes follow the cloud, including deletion.
 * A legacy draft with no baseline can add/replace its own nodes, but cannot delete unseen nodes.
 */
export const mergeSaveGraphs = (local: SaveGraph, remote: SaveGraph, base: SaveBaseline | null, current: SaveBaseline): SaveGraph => {
  const delta = buildSaveDelta(base, current)
  const merge = <T extends SaveGraph['nodes'][number]>(left: T[], right: T[], upsert: string[], deleted: string[]) => {
    const changed = new Set(upsert), removed = new Set(deleted)
    const result = new Map(right.filter(item => !removed.has(item.id)).map(item => [item.id, item]))
    left.forEach(item => {
      if (!changed.has(item.id)) return
      const other = result.get(item.id)
      const receipt = left === local.nodes && other && isTaskReceipt(item, other)
      if (other && left === local.nodes && (receipt || (base?.fields?.[item.id] && current.fields?.[item.id]))) {
        const groups = nodeGroups(other), ours = nodeGroups(item)
        for (const key of NODE_GROUPS) {
          if (receipt && key === 'media') {
            // Preserve local presentation and pending edits. A terminal
            // receipt also carries the actual result, including its outputs.
            if (other.status === 'running') {
              groups.media = { ...ours.media, status: 'running', error: undefined,
                taskId: other.taskId || other.outputs?.task_id,
                outputs: { ...item.outputs, ...other.outputs },
                data: { ...ours.media!.data, generationStage: other.data?.generationStage || 'queued' } }
            }
            continue
          }
          if (!base?.fields?.[item.id] || base.fields[item.id]![key] !== current.fields?.[item.id]?.[key]) groups[key] = ours[key]!
        }
        result.set(item.id, joinGroups(item.id, groups) as T)
      } else result.set(item.id, item)
    })
    return [...result.values()]
  }
  const nodes = merge(local.nodes, remote.nodes, delta.upsert_nodes, delta.delete_nodes)
  const ids = new Set(nodes.map(node => node.id))
  return {
    title: delta.title_changed ? local.title : remote.title,
    viewport: delta.viewport_changed ? local.viewport : remote.viewport,
    nodes,
    edges: merge(local.edges, remote.edges, delta.upsert_edges, delta.delete_edges)
      .filter(edge => ids.has(edge.source) && ids.has(edge.target))
  }
}

export type JournalDraft = { graph: SaveGraph; base: SaveBaseline | null; fingerprint: SaveBaseline; savedAt: number }

// Cloud revision checks cannot detect two offline writers that started from
// the same revision. Compare the edited groups before flattening their graphs.
export const hasJournalConflict = (drafts: JournalDraft[]) => drafts.some((a, i) =>
  drafts.slice(0, i).some(b => hasCanvasWriteConflict(a.base, a.fingerprint, b.fingerprint, a.graph, b.graph)
    && hasCanvasWriteConflict(b.base, b.fingerprint, a.fingerprint, b.graph, a.graph)))

export const draftLabel = ({ graph, base, fingerprint, savedAt }: JournalDraft, index: number) => {
  const delta = buildSaveDelta(base, fingerprint)
  const node = graph.nodes.find(n => delta.upsert_nodes.includes(n.id)
    && base?.fields?.[n.id]?.prompt !== fingerprint.fields?.[n.id]?.prompt)
  const preview = String(node?.inputs?.prompt || node?.data?.promptDraft || '').slice(0, 40)
  return [`草稿 ${index + 1}`, new Date(savedAt).toLocaleString(), graph.title.slice(0, 32), preview].filter(Boolean).join(' · ')
}

// A preferred edge edit can also resolve a conflict with removal of its
// endpoint. Bring that endpoint back before mergeSaveGraphs filters edges.
export const preferJournalDraft = (draft: JournalDraft, editor: SaveGraph): SaveGraph => {
  const { graph, base, fingerprint } = draft
  const changed = new Set(buildSaveDelta(base, fingerprint).upsert_edges)
  const required = new Set(graph.edges.filter(e => changed.has(e.id)).flatMap(e => [e.source, e.target]))
  for (const node of editor.nodes) required.delete(node.id)
  const target = { ...editor, nodes: editor.nodes.concat(graph.nodes.filter(n => required.has(n.id))) }
  return { ...mergeSaveGraphs(graph, target, base, fingerprint), viewport: editor.viewport }
}

/** Async generation/upload controllers retain node references across saves. */
export const reconcileLiveCanvasNodes = <T extends { id: string; data?: Record<string, any> }>(
  liveNodes: T[], localNodes: SaveGraph['nodes'], mergedNodes: SaveGraph['nodes'], hydrate: (node: SaveGraph['nodes'][number]) => T
): T[] => {
  const live = new Map(liveNodes.map(node => [node.id, node]))
  const local = new Map(localNodes.map(node => [node.id, node]))
  return mergedNodes.map(node => {
    const existing = live.get(node.id)
    if (existing && (existing.data?.uploadPending || local.get(node.id) === node)) return existing
    const next = hydrate(node)
    if (!existing) return next
    // Replace the saved fields in place, including removals (e.g. cleared task
    // identity/error), without invalidating an active controller's reference.
    for (const key of Object.keys(existing)) {
      if (!(key in next)) delete (existing as Record<string, any>)[key]
    }
    return Object.assign(existing, next)
  })
}

/** Dispatch persists only its target; other dirty nodes/edges are still unsent. */
export const submittedNodeBaseline = (base: SaveBaseline | null, captured: SaveBaseline, nodeId: string): SaveBaseline => ({
  ...(base || { version: 1 as const, title: '', viewport: '', nodes: {}, edges: {} }),
  nodes: { ...(base?.nodes || {}), ...(captured.nodes[nodeId] ? { [nodeId]: captured.nodes[nodeId] } : {}) },
  fields: { ...(base?.fields || {}), ...(captured.fields?.[nodeId] ? { [nodeId]: captured.fields[nodeId] } : {}) }
})
