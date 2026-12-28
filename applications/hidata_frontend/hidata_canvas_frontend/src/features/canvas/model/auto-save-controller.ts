import { readonly, ref } from 'vue'
import type { CanvasWorkflowRequest } from '@hidata/frontend-sdk/api'
import type { AutoSaveStatus, CanvasWorkflow } from '../../../entities/canvas/model/types.ts'

export type CanvasSaveCapture = {
  payload: CanvasWorkflowRequest
  content: string
  draftKey: string
  fingerprint: import('./save-merge').SaveBaseline
  originalBaseline?: import('./save-merge').SaveBaseline | null
  recoveryEntries?: Array<[string, string]>
}

export type CanvasAutoSaveOptions = {
  readOnly: boolean
  hasAuthSession: () => boolean
  isOnline: () => boolean
  workflow: {
    isEmpty: () => boolean
    content: () => string
    capture: () => CanvasSaveCapture | Promise<CanvasSaveCapture>
    save: (payload: CanvasWorkflowRequest) => Promise<CanvasWorkflow>
    acceptIdentity: (workflow: CanvasWorkflow) => void
    reconcile: (workflow: CanvasWorkflow, captured: CanvasSaveCapture) => string | void | Promise<string | void>
  }
  draft: {
    owns: () => boolean
    key: () => string
    save: () => boolean
    remove: (key: string) => void
  }
  timers: {
    set: (callback: () => void, delay: number) => number
    clear: (timer: number) => void
  }
}

/** Owns save versions, status, coalescing and retries for one Canvas route instance. */
export const createCanvasAutoSave = (options: CanvasAutoSaveOptions) => {
  const status = ref<AutoSaveStatus>('saved')
  let remoteTimer = 0
  let retryTimer = 0
  let maxWaitTimer = 0
  let saveLoop: Promise<void> | null = null
  let changeVersion = 0
  let requestedVersion = 0
  let completedVersion = 0
  let retryAttempt = 0
  let cloudContent = ''
  const rejectedNotice = ref('')
  let rejected: { content: string; error: unknown } | undefined
  const clearRejection = () => {
    rejected = undefined
    rejectedNotice.value = ''
  }

  // Never send an unchanged rejected document on focus, reconnect or
  // navigation. Compare the capture, not live edits made during the request.
  const saveCaptured = async (captured: CanvasSaveCapture) => {
    if (rejected?.content === captured.content) throw rejected.error
    clearRejection()
    try {
      return await options.workflow.save(captured.payload)
    } catch (error) {
      const status = (error as { status?: number })?.status
      if (status === 413 || status === 422) rejected = { content: captured.content, error }
      throw error
    }
  }
  let disposed = false
  let submissionPaused = false
  let submissionTail: Promise<unknown> = Promise.resolve()

  const hasPendingChanges = () => completedVersion < requestedVersion
  const isContentSynced = (content: string) => (
    status.value === 'saved' && !hasPendingChanges() && cloudContent === content
  )

  const initialize = (requiresSave: boolean, content: string) => {
    cloudContent = requiresSave ? '' : content
    clearRejection()
    changeVersion = requiresSave ? 1 : 0
    requestedVersion = changeVersion
    completedVersion = 0
    status.value = requiresSave ? 'pending' : 'saved'
  }

  const cancelScheduled = () => {
    options.timers.clear(remoteTimer)
    options.timers.clear(retryTimer)
    options.timers.clear(maxWaitTimer)
    maxWaitTimer = 0
  }

  const acknowledgeSave = async (workflow: CanvasWorkflow, captured: CanvasSaveCapture, savingVersion: number) => {
    if (!options.draft.owns()) return false
    options.workflow.acceptIdentity(workflow)
    const reconciledContent = await options.workflow.reconcile(workflow, captured)
    if (!options.draft.owns()) return false
    cloudContent = reconciledContent ?? captured.content
    // Edits made during the request remain pending until separately saved.
    if (options.workflow.content() !== cloudContent && requestedVersion === savingVersion) {
      requestedVersion = ++changeVersion
    }
    options.timers.clear(retryTimer)
    retryAttempt = 0
    completedVersion = savingVersion
    status.value = hasPendingChanges() ? 'saving' : 'saved'
    const localSaved = options.draft.save()
    const currentKey = options.draft.key()
    if (localSaved && captured.draftKey && captured.draftKey !== currentKey) options.draft.remove(captured.draftKey)
    return true
  }

  const saveRemote = (): Promise<void> => {
    if (options.readOnly || submissionPaused) return Promise.resolve()
    if (!options.draft.owns()) return Promise.reject(new Error('画布草稿归属已变化，请重新打开画布'))
    if (!hasPendingChanges()) return saveLoop || Promise.resolve()
    if (!options.hasAuthSession() || !options.isOnline()) {
      status.value = 'local'
      options.draft.save()
      return Promise.reject(new Error('网络不可用，画布等待同步'))
    }
    status.value = 'saving'
    if (!saveLoop) {
      const operation = (async () => {
        // Capture when each request starts: new edits coalesce into the next
        // snapshot, and a preceding response may have assigned a workflow ID.
        while (hasPendingChanges() && options.draft.owns() && !submissionPaused) {
          const savingVersion = requestedVersion
          if (options.workflow.content() === cloudContent) {
            clearRejection()
            completedVersion = savingVersion
            status.value = 'saved'
            options.draft.save()
            break
          }
          const captured = await options.workflow.capture()
          if (!options.draft.owns()) return
          const workflow = await saveCaptured(captured)
          // A reopened route owns its newer draft; never apply the old response.
          if (!(await acknowledgeSave(workflow, captured, savingVersion))) return
        }
        status.value = hasPendingChanges() ? 'pending' : 'saved'
      })()
      const tracked = operation.finally(() => {
        if (saveLoop === tracked) saveLoop = null
      })
      saveLoop = tracked
    }
    // A caller can join the tracked promise just as it is settling. If an
    // edit arrived at that boundary, drain its version before resolving flush.
    return saveLoop.then(() => hasPendingChanges() && !submissionPaused ? saveRemote() : undefined)
  }

  const scheduleRetry = (error?: unknown) => {
    if (options.readOnly || disposed || !options.draft.owns()) return
    status.value = options.hasAuthSession() && options.isOnline() ? 'error' : 'local'
    const localSaved = options.draft.save()
    options.timers.clear(retryTimer)
    if ((error as { canvasWriteBlocked?: boolean })?.canvasWriteBlocked) return
    if (rejected && rejected.error === error) {
      rejectedNotice.value = localSaved
        ? '云端未保存，已保留本机草稿。请检查节点和连线或减少画布内容，修改后会自动重试。'
        : '云端和本机都未保存。请先导出草稿，再调整画布内容。'
      return
    }
    retryAttempt += 1
    const delay = Math.min(30_000, 2_000 * (2 ** Math.min(retryAttempt - 1, 4)))
    retryTimer = options.timers.set(() => {
      if (!options.hasAuthSession() || !options.isOnline()) {
        scheduleRetry()
        return
      }
      void saveRemote().catch(scheduleRetry)
    }, delay)
  }

  const schedule = (markChanged = true) => {
    if (options.readOnly || disposed) return
    options.timers.clear(remoteTimer)
    if (markChanged) requestedVersion = ++changeVersion
    if (!options.hasAuthSession()) {
      status.value = 'local'
      return
    }
    if (options.workflow.isEmpty() && !hasPendingChanges()) return
    status.value = saveLoop ? 'saving' : 'pending'
    if (submissionPaused) return
    const run = () => {
      options.timers.clear(remoteTimer)
      options.timers.clear(maxWaitTimer)
      maxWaitTimer = 0
      void saveRemote().catch(scheduleRetry)
    }
    remoteTimer = options.timers.set(run, 900)
    // Continuous typing/dragging must not postpone a cloud write forever.
    if (!maxWaitTimer) maxWaitTimer = options.timers.set(run, 5_000)
  }

  const flush = async () => {
    if (options.readOnly) return
    await submissionTail.catch(() => undefined)
    cancelScheduled()
    if (!options.draft.owns()) throw new Error('画布草稿归属已变化，请重新打开画布')
    if (!options.hasAuthSession()) {
      status.value = 'local'
      if (!options.draft.save()) throw new Error('本地草稿保存失败')
      return
    }
    if (!hasPendingChanges() && !saveLoop && (options.workflow.isEmpty() || options.workflow.content() === cloudContent)) {
      if (!options.draft.save()) throw new Error('本地草稿保存失败')
      return
    }
    requestedVersion = ++changeVersion
    status.value = saveLoop ? 'saving' : 'pending'
    // Persist the dirty recovery copy before network activity or pagehide.
    options.draft.save()
    try {
      await saveRemote()
    } catch (error) {
      scheduleRetry(error)
      throw error
    }
  }

  // Pause new cloud writes, drain only the already-started save, then capture
  // the submission with its acknowledged tokens. Do not flush the dirty graph
  // in a loop before dispatch: prepare_generation durably saves the target.
  const withSubmission = <T>(submit: () => Promise<T>): Promise<T> => {
    const operation = submissionTail.catch(() => undefined).then(async () => {
      if (disposed || !options.draft.owns()) throw new Error('画布已关闭，请重新打开后操作')
      submissionPaused = true
      cancelScheduled()
      try {
        await saveLoop
        if (disposed || !options.draft.owns()) throw new Error('画布已关闭，请重新打开后操作')
        return await submit()
      } finally {
        submissionPaused = false
        // Local edits continued to be journaled while the request was in flight.
        if (!disposed && options.draft.owns()) {
          const current = options.workflow.content()
          if (current !== cloudContent && current !== rejected?.content) schedule()
        }
      }
    })
    submissionTail = operation.catch(() => undefined)
    return operation
  }

  // Navigation acknowledges one current snapshot instead of waiting for the
  // entire dirty-save loop while task progress keeps producing more changes.
  const flushForNavigation = async () => {
    if (options.readOnly) return
    await withSubmission(async () => {
      if (options.workflow.content() === cloudContent) {
        clearRejection()
        completedVersion = requestedVersion
        status.value = 'saved'
        options.draft.save()
        return
      }
      options.draft.save()
      if (!options.hasAuthSession() || !options.isOnline()) {
        status.value = 'local'
        throw new Error('网络不可用，画布等待同步')
      }
      const savingVersion = (requestedVersion = ++changeVersion)
      status.value = 'saving'
      try {
        const captured = await options.workflow.capture()
        if (!options.draft.owns()) throw new Error('画布已切换')
        const workflow = await saveCaptured(captured)
        if (!(await acknowledgeSave(workflow, captured, savingVersion))) throw new Error('画布已切换')
      } catch (error) {
        scheduleRetry(error)
        throw error
      }
    })
    // Vue's deep watcher can mark a canonical receipt as changed even though
    // its serialized content is identical. That is already acknowledged.
    if (options.draft.owns() && options.workflow.content() === cloudContent) {
      completedVersion = requestedVersion
      status.value = 'saved'
    }
  }

  return {
    withSubmission,
    status: readonly(status),
    rejectedNotice: readonly(rejectedNotice),
    initialize,
    hasPendingChanges,
    isContentSynced,
    schedule,
    flush,
    flushForNavigation,
    cancelScheduled,
    markHydratedSaved: () => { status.value = 'saved' },
    localWriteFailed: () => {
      if (!options.hasAuthSession()) status.value = 'error'
    },
    dispose: () => {
      disposed = true
      cancelScheduled()
      // In-flight saves may finish under their draft lease. Navigation already
      // waits for them; stopping retry timers must not abort durable writes.
    }
  }
}
