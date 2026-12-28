import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'

// Canvas workflow session state: identity, save protocol and hydration
// markers that the page, draft persistence and autosave share.
const hooks = registerSourceHooks()
test.after(() => hooks.deregister())

const {
  acceptCanvasSaveCapabilities,
  canvasBaselineGuardFields,
  canvasDraftSessionFields,
  canvasSessionWorkflowId,
  createCanvasSessionState,
  isCanvasHydrationSynced,
  markCanvasHydrated,
  resetCanvasSession,
  restoreCanvasSessionFromDraft
} = await import('../src/features/canvas/model/canvas-session-state.ts')
const { buildCanvasDraftRecord } = await import('../src/features/canvas/model/draft-journal.ts')

const hash = (char: string) => char.repeat(64)
const validBaseline = () => ({
  version: 1 as const,
  nodes: { a: hash('a') },
  edges: {},
  title: hash('b'),
  viewport: hash('c'),
  epoch: '3',
  titleToken: 'tt',
  serverNodes: { a: { token: 'node-a', groups: { position: 'p' } } }
})

test('a new session starts unconfirmed with no baseline', () => {
  const session = createCanvasSessionState('canvas-1', 'save-1')
  assert.deepEqual(session, {
    clientWorkflowId: 'canvas-1',
    workflowConfirmed: false,
    saveSessionId: 'save-1',
    saveSequence: 0,
    saveBaseline: null,
    saveDeltaSupported: false,
    saveMergeSupported: false,
    hydrationContent: '',
    hydrationWasDirty: false,
    requiresInitialRemoteSave: false
  })
})

test('draft session fields keep the stored record layout', () => {
  const session = createCanvasSessionState('canvas-1', 'save-1')
  session.workflowConfirmed = true
  session.saveSequence = 4
  const record = buildCanvasDraftRecord({
    ...canvasDraftSessionFields(session),
    storageVersion: 2,
    userId: 7,
    workflowId: 'wf-1'
  }, { title: 't', nodes: [], edges: [], viewport: { zoom: 1, panX: 0, panY: 0 } }, false, 10)
  // Same order the page wrote before the state was extracted.
  assert.deepEqual(Object.keys(record), [
    'remoteCreated', 'clientWorkflowId', 'saveSessionId', 'saveSequence', 'saveBaseline',
    'saveDeltaSupported', 'saveMergeSupported', 'storageVersion', 'userId', 'workflowId',
    'title', 'nodes', 'edges', 'viewport', 'cloudSynced', 'savedAt'
  ])
  assert.equal(record.remoteCreated, true)
  assert.equal(record.saveSequence, 4)
  assert.equal(record.saveSessionId, 'save-1')
})

test('draft fields are read at call time, not captured at creation', () => {
  const session = createCanvasSessionState('canvas-1', 'save-1')
  session.saveSessionId = 'save-after-lock'
  session.saveSequence = 9
  const fields = canvasDraftSessionFields(session)
  assert.equal(fields.saveSessionId, 'save-after-lock')
  assert.equal(fields.saveSequence, 9)
})

test('restoring a draft adopts identity, protocol flags and a valid baseline', () => {
  const session = createCanvasSessionState('canvas-new', 'save-1')
  restoreCanvasSessionFromDraft(session, {
    remoteCreated: true,
    clientWorkflowId: 'canvas-old',
    workflowId: 'wf-1',
    saveBaseline: validBaseline(),
    saveDeltaSupported: true,
    saveMergeSupported: true
  }, 'wf-1')
  assert.equal(session.workflowConfirmed, true)
  assert.equal(session.clientWorkflowId, 'canvas-old')
  assert.equal(session.saveBaseline?.epoch, '3')
  assert.equal(session.saveDeltaSupported, true)
  assert.equal(session.saveMergeSupported, true)
})

test('restoring keeps unconfirmed and legacy drafts conservative', () => {
  const session = createCanvasSessionState('canvas-new', 'save-1')
  restoreCanvasSessionFromDraft(session, { remoteCreated: false, workflowId: 'wf-1', saveBaseline: { version: 2 } }, 'wf-1')
  assert.equal(session.workflowConfirmed, false, 'remoteCreated=false is never treated as created')
  assert.equal(session.clientWorkflowId, 'wf-1', 'older drafts fall back to their workflow id')
  assert.equal(session.saveBaseline, null, 'unknown baseline formats are discarded')
  assert.equal(session.saveDeltaSupported, false)

  const legacy = createCanvasSessionState('canvas-keep', 'save-1')
  restoreCanvasSessionFromDraft(legacy, {}, '')
  assert.equal(legacy.workflowConfirmed, false, 'no workflow id means nothing was confirmed')
  assert.equal(legacy.clientWorkflowId, 'canvas-keep')

  const implicit = createCanvasSessionState('c', 's')
  restoreCanvasSessionFromDraft(implicit, { workflowId: 'wf-9' }, 'wf-9')
  assert.equal(implicit.workflowConfirmed, true, 'drafts without remoteCreated predate the flag and were remote')
})

test('reset starts a new uncreated workflow but keeps the tab save identity', () => {
  const session = createCanvasSessionState('canvas-1', 'save-1')
  Object.assign(session, {
    workflowConfirmed: true, saveSequence: 8, saveBaseline: validBaseline(),
    saveDeltaSupported: true, saveMergeSupported: true,
    hydrationContent: 'x', hydrationWasDirty: true
  })
  resetCanvasSession(session, 'canvas-2')
  assert.equal(session.workflowConfirmed, false)
  assert.equal(session.clientWorkflowId, 'canvas-2')
  assert.equal(session.saveSequence, 0)
  assert.equal(session.saveBaseline, null)
  assert.equal(session.saveDeltaSupported, false)
  assert.equal(session.saveMergeSupported, false)
  assert.equal(session.saveSessionId, 'save-1', 'tab save identity survives a reset')
  assert.equal(session.hydrationContent, 'x', 'hydration markers are owned by the load path')
})

test('server capabilities are adopted only for literal true', () => {
  const session = createCanvasSessionState('c', 's')
  acceptCanvasSaveCapabilities(session, { save_delta_supported: true, save_merge_supported: 'yes' })
  assert.equal(session.saveDeltaSupported, true)
  assert.equal(session.saveMergeSupported, false)
  acceptCanvasSaveCapabilities(session, {})
  assert.equal(session.saveDeltaSupported, false)
})

test('hydration sync requires unchanged content and a clean hydrated draft', () => {
  const session = createCanvasSessionState('c', 's')
  markCanvasHydrated(session, '{"a":1}', false)
  assert.equal(isCanvasHydrationSynced(session, '{"a":1}'), true)
  assert.equal(isCanvasHydrationSynced(session, '{"a":2}'), false)
  markCanvasHydrated(session, '{"a":1}', true)
  assert.equal(isCanvasHydrationSynced(session, '{"a":1}'), false, 'a dirty local draft still needs a cloud save')
})

test('baseline guard fields match the previous inline payload shape', () => {
  assert.deepEqual(canvasBaselineGuardFields(null), {
    save_epoch: '0', save_guard: { epoch: '0', title_token: '', nodes: {} }
  })
  const baseline = validBaseline()
  assert.deepEqual(canvasBaselineGuardFields(baseline as any), {
    save_epoch: '3', save_guard: { epoch: '3', title_token: 'tt', nodes: baseline.serverNodes }
  })
})

test('effective workflow id prefers the server id', () => {
  const session = createCanvasSessionState('canvas-local', 's')
  assert.equal(canvasSessionWorkflowId(session, ''), 'canvas-local')
  assert.equal(canvasSessionWorkflowId(session, 'wf-1'), 'wf-1')
  session.clientWorkflowId = 'canvas-next'
  assert.equal(canvasSessionWorkflowId(session, ''), 'canvas-next', 'reads the live value')
})
