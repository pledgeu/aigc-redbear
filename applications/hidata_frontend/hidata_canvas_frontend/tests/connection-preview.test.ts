import assert from 'node:assert/strict'
import test from 'node:test'
import { createConnectionPreview } from '../src/features/canvas/model/connection-preview.ts'

test('pointer bursts draw the latest endpoint once per frame, with pan and zoom', () => {
  const frames = new Map<number, FrameRequestCallback>()
  let nextId = 0, reads = 0, writes = 0
  let d: string | null = null
  const path = {
    ownerSVGElement: { getBoundingClientRect: () => { reads++; return { left: -100, top: 50 } } },
    setAttribute: (_name: string, value: string) => { writes++; d = value },
    removeAttribute: () => { d = null }
  } as unknown as SVGPathElement
  const preview = createConnectionPreview({
    getPath: () => path,
    getZoom: () => .5,
    requestFrame: callback => { frames.set(++nextId, callback); return nextId },
    cancelFrame: id => { frames.delete(id) }
  })
  const flush = () => {
    const callbacks = [...frames.values()]
    frames.clear()
    callbacks.forEach(callback => callback(0))
  }
  for (let x = 1; x <= 100; x++) preview.update({ x: 0, y: 100 }, { x, y: 150 })
  assert.equal(frames.size, 1)
  assert.equal(reads, 0, 'pointer handlers must not force layout')
  flush()
  assert.equal(reads, 1)
  assert.equal(writes, 1)
  assert.equal(d, 'M 200 100 C 270 100, 330 200, 400 200')

  preview.update({ x: 0, y: 100 }, { x: 300, y: 300 })
  preview.clear()
  flush()
  assert.equal(frames.size, 0)
  assert.equal(d, null, 'finishing/cancelling before the frame must not leave a ghost wire')
  assert.equal(writes, 1)
  preview.update({ x: 0, y: 100 }, { x: 100, y: 150 })
  flush()
  assert.equal(writes, 2, 'a new drag works after cancellation')
})
