import type {
  CanvasEdge,
  CanvasNode
} from '../../../entities/canvas/model/types'

export type CanvasHistorySnapshot = {
  nodes: CanvasNode[]
  edges: CanvasEdge[]
  zoom: number
  panX: number
  panY: number
  title: string
}

type CanvasHistoryOptions = {
  readSnapshot: () => CanvasHistorySnapshot
  applySnapshot: (snapshot: CanvasHistorySnapshot) => void
  canCommit: () => boolean
  canSchedule?: () => boolean
  notify: (message: string) => void
  settleApply?: (release: () => void) => void
  historyLimit?: number
  commitDelay?: number
  onAvailabilityChange?: (availability: { undo: boolean; redo: boolean }) => void
}

// Poll and submission callbacks retain a node reference. Only reuse it for
// the exact same running request in this editor, never a new task or record.
export const restoreHistoryNodes = (live: CanvasNode[], restored: CanvasNode[]) => {
  const running = new Map(live.filter(node => node.status === 'running').map(node => [node.id, node]))
  return restored.map(node => {
    const current = running.get(node.id)
    if (!current || node.status !== 'running' || node.type !== current.type
      || (!node.taskId && !node.data?.generationRequestKey)
      || node.taskId !== current.taskId
      || node.data?.generationRequestKey !== current.data?.generationRequestKey) return node
    for (const key of Object.keys(current)) {
      if (!(key in node)) delete (current as Record<string, any>)[key]
    }
    return Object.assign(current, node)
  })
}

export const createCanvasHistory = (
  options: CanvasHistoryOptions
) => {
  // Keep detached, immutable snapshots. Only materialize a graph when restoring it.
  const undoStack: string[] = []
  const redoStack: string[] = []
  const historyLimit = options.historyLimit ?? 50
  const commitDelay = options.commitDelay ?? 180
  let current = ''
  let applying = false
  let commitTimer: ReturnType<typeof setTimeout> | undefined

  const publishAvailability = () => options.onAvailabilityChange?.({
    undo: undoStack.length > 0,
    redo: redoStack.length > 0
  })

  const captureSnapshot = () => JSON.stringify(options.readSnapshot())

  const clearPendingCommit = () => {
    if (commitTimer === undefined) return
    clearTimeout(commitTimer)
    commitTimer = undefined
  }

  const resetBaseline = () => {
    clearPendingCommit()
    undoStack.length = 0
    redoStack.length = 0
    current = captureSnapshot()
    publishAvailability()
  }

  const commit = () => {
    clearPendingCommit()
    if (applying || !options.canCommit()) return
    const serialized = captureSnapshot()
    if (!current) {
      current = serialized
      return
    }
    if (serialized === current) return
    undoStack.push(current)
    if (undoStack.length > historyLimit) undoStack.shift()
    redoStack.length = 0
    current = serialized
    publishAvailability()
  }

  const scheduleCommit = () => {
    if (
      applying
      || !options.canCommit()
      || (options.canSchedule && !options.canSchedule())
    ) return
    clearPendingCommit()
    commitTimer = setTimeout(commit, commitDelay)
  }

  const apply = (snapshot: string) => {
    applying = true
    options.applySnapshot(JSON.parse(snapshot))
    // The editor may normalize the restored viewport or node data.
    current = captureSnapshot()
    const release = () => {
      applying = false
    }
    if (options.settleApply) {
      options.settleApply(release)
    } else {
      queueMicrotask(release)
    }
  }

  const undo = () => {
    commit()
    const previous = undoStack.pop()
    if (!previous) {
      return false
    }
    redoStack.push(captureSnapshot())
    apply(previous)
    publishAvailability()
    return true
  }

  const redo = () => {
    commit()
    const next = redoStack.pop()
    if (!next) {
      return false
    }
    undoStack.push(captureSnapshot())
    apply(next)
    publishAvailability()
    return true
  }

  return {
    resetBaseline,
    commit,
    scheduleCommit,
    undo,
    redo,
    clearPendingCommit
  }
}
