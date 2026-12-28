import test from 'node:test'
import assert from 'node:assert/strict'
import { markUnacceptedSubmissionFailed } from '../src/features/canvas/model/submission-intent.ts'

test('a rejected submission clears recovery identity while preserving editable content and prior media', () => {
  const node = { id: 'video', status: 'running', inputs: {prompt: 'apple tree'}, config: {model: 'SD2.5'},
    outputUrl: '/old.mp4', outputs: {video_url: '/old.mp4'},
    data: {generationRequestKey: 'rejected', generationStage: 'submission_unknown', videoGenerationVersions: [{url:'/old.mp4'}]} }
  assert.equal(markUnacceptedSubmissionFailed(node, 'model unavailable'), true)
  assert.equal(node.status, 'failed')
  assert.equal(node.error, 'model unavailable')
  assert.equal(node.data.generationRequestKey, undefined)
  assert.equal(node.data.generationStage, 'submission_rejected')
  assert.equal(node.inputs.prompt, 'apple tree')
  assert.equal(node.config.model, 'SD2.5')
  assert.equal(node.outputUrl, '/old.mp4')
  assert.equal(node.data.videoGenerationVersions.length, 1)
})

test('never erase an accepted task when its status lookup fails', () => {
  for (const receipt of [{taskId:'GT1'}, {outputs:{task_id:'GT1'}}, {data:{generation_task_id:123}}]) {
    const node = {id:'video',status:'running',...receipt}
    const before = structuredClone(node)
    assert.equal(markUnacceptedSubmissionFailed(node, '404'), false)
    assert.deepEqual(node,before)
  }
})
