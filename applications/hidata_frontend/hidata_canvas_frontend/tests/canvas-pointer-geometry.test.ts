import assert from 'node:assert/strict'
import test from 'node:test'
import {
  getCanvasDragDelta,
  getCanvasSelectionBoxNodeIds
} from '../src/features/canvas/model/canvas-geometry.ts'

// Text nodes are 390x390 on the board, which keeps the hit maths readable.
const node = (id: string, x: number, y: number, data: Record<string, unknown> = {}) => ({
  id, type: 'text', x, y, inputs: {}, outputs: {}, config: {}, data
}) as any

const stage = { left: 100, top: 50 }

test('rubber-band selection hits nodes by board geometry in either drag direction', () => {
  const nodes = [node('a', 0, 0), node('b', 1000, 0), node('c', 0, 1000)]
  const viewport = { panX: 0, panY: 0, zoom: 1 }
  const box = { startX: 10, startY: 10, currentX: 20, currentY: 20 }
  assert.deepEqual(getCanvasSelectionBoxNodeIds(nodes, box, stage, viewport), ['a'])
  const reversed = { startX: 1010, startY: 20, currentX: 380, currentY: 10 }
  assert.deepEqual(getCanvasSelectionBoxNodeIds(nodes, reversed, stage, viewport), ['a', 'b'])
  const edgeTouch = { startX: 390, startY: 0, currentX: 395, currentY: 5 }
  assert.deepEqual(getCanvasSelectionBoxNodeIds(nodes, edgeTouch, stage, viewport), ['a'], 'touching the edge counts')
})

test('selection respects pan and zoom', () => {
  const nodes = [node('a', 0, 0), node('b', 1000, 0)]
  const zoomedOut = { panX: 0, panY: 0, zoom: .25 }
  assert.deepEqual(
    getCanvasSelectionBoxNodeIds(nodes, { startX: 240, startY: 0, currentX: 260, currentY: 10 }, stage, zoomedOut),
    ['b'],
    'b starts at 250px when zoomed to 25%'
  )
  const panned = { panX: -1000, panY: 0, zoom: 1 }
  assert.deepEqual(
    getCanvasSelectionBoxNodeIds(nodes, { startX: 0, startY: 0, currentX: 10, currentY: 10 }, stage, panned),
    ['b']
  )
})

test('selection expands to whole groups and skips hidden nodes', () => {
  const nodes = [
    node('a', 0, 0, { groupId: 'g' }),
    node('far', 5000, 5000, { groupId: 'g' }),
    node('hidden', 0, 0, { hiddenFromCanvas: true }),
    node('hiddenMember', 6000, 6000, { groupId: 'g', hiddenFromCanvas: true }),
    node('other', 9000, 9000, { groupId: 'h' })
  ]
  assert.deepEqual(
    getCanvasSelectionBoxNodeIds(nodes, { startX: 0, startY: 0, currentX: 5, currentY: 5 }, stage, { panX: 0, panY: 0, zoom: 1 }),
    ['a', 'far']
  )
})

test('drag delta converts to board units and snaps the anchor to the 36px grid', () => {
  assert.deepEqual(getCanvasDragDelta(50, -20, .5), { deltaX: 100, deltaY: -40 })
  assert.deepEqual(getCanvasDragDelta(50, -20, .5, { x: 10, y: 10 }), { deltaX: 98, deltaY: -46 })
  const anchor = { x: 13, y: 70 }
  const { deltaX, deltaY } = getCanvasDragDelta(7, 3, 1, anchor)
  assert.equal((anchor.x + deltaX) % 36, 0)
  assert.equal((anchor.y + deltaY) % 36, 0)
  assert.deepEqual(getCanvasDragDelta(0, 0, 2, { x: 36, y: 72 }), { deltaX: 0, deltaY: 0 }, 'aligned nodes stay put')
})
