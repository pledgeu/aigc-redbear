import assert from 'node:assert/strict'
import test from 'node:test'
import { parseScene3D, buildScene3D, disposeScene3D } from '../src/features/canvas/model/scene3d.ts'
import { animateScene3D } from '../src/features/canvas/model/scene3d-animation.ts'
import * as THREE from '../node_modules/three/build/three.module.js'
import { scene3DSavedVideoKey } from '../src/features/canvas/model/scene3d-video-state.ts'

test('a persisted 3D film prevents repeated auto rendering when the source marker was lost', () => {
  const source = { id: 'duck', type: 'scene3d', taskId: 'task-a', outputs: {}, data: {} }
  const film = { id: 'film', type: 'video', status: 'succeeded', outputs: { video_url: '/api/upload/content/10' },
    data: { generatedFromScene3D: 'duck', generatedFromTask: 'task-a' } }
  const saved = JSON.parse(JSON.stringify([source, film]))
  assert.equal(scene3DSavedVideoKey(saved[0], saved), 'task-a')
  saved[0].taskId = 'task-b'
  assert.equal(scene3DSavedVideoKey(saved[0], saved), '')
})

test('unrelated, failed or empty 3D films do not suppress a missing automatic result', () => {
  const source = { id: 'duck', taskId: 'task-a', outputs: {}, data: {} }
  const film = { id: 'film', type: 'video', status: 'succeeded', outputs: { video_url: '/api/upload/content/10' },
    data: { generatedFromScene3D: 'other', generatedFromTask: 'task-a' } }
  assert.equal(scene3DSavedVideoKey(source, [film]), '')
  film.data.generatedFromScene3D = 'duck'; film.status = 'failed'
  assert.equal(scene3DSavedVideoKey(source, [film]), '')
  film.status = 'succeeded'; film.outputs = {}
  assert.equal(scene3DSavedVideoKey(source, [film]), '')
})

test('seeking is deterministic and camera/objects animate from their saved transforms', () => {
  const data = parseScene3D(JSON.stringify({ format: 'hidata.scene3d.v1', title: 'animated', animation: { duration: 8, orbit: 90 }, objects: [{ geometry: { type: 'box' }, animation: { rotate: [0, 1, 0], float: { amplitude: 1, period: 4 } } }] }))
  const model = buildScene3D(data), camera = new THREE.PerspectiveCamera(), origin = new THREE.Vector3(5, 3, 5), target = new THREE.Vector3()
  animateScene3D(model, camera, origin, target, data, 1, 8)
  const first = model.children[0].position.clone(), shot = camera.position.clone()
  animateScene3D(model, camera, origin, target, data, 6, 8)
  animateScene3D(model, camera, origin, target, data, 1, 8)
  assert.ok(first.equals(model.children[0].position)); assert.ok(shot.equals(camera.position))
  assert.equal(model.children[0].rotation.y, 1)
  assert.notDeepEqual(camera.position.toArray(), origin.toArray())
  disposeScene3D(model)
})

test('generated scene data cannot request executable geometry and keeps legacy models readable', () => {
  const data = parseScene3D(JSON.stringify({ format: 'hidata.scene3d.v1', objects: [{ geometry: { type: 'sphere' } }] }))
  assert.equal(data.animation.duration, 8)
  disposeScene3D(buildScene3D(data))
  assert.throws(() => buildScene3D({ ...data, objects: [{ geometry: { type: 'script', code: 'fetch(1)' } }] }))
  assert.throws(() => parseScene3D(JSON.stringify({ ...data, animation: { orbit: 10000 } })))
})

test('earbuds reconstruction has independent moving parts, three palettes, and deterministic product film', async () => {
  const { setEarbudsColor, earbudsClips } = await import('../src/features/canvas/model/scene3d-earbuds.ts')
  const data = parseScene3D(JSON.stringify({ format: 'hidata.scene3d.v1', objects: [], product: { type: 'wireless-earbuds.v1', colorway: 'cream', lidOpen: true, budsOut: true, animate: true } }))
  const model = buildScene3D(data), camera = new THREE.PerspectiveCamera(), origin = new THREE.Vector3(5.1, 3.2, 6.5), target = new THREE.Vector3(0, 1.35, 0)
  for (const name of ['CaseBase', 'CaseLidPivot', 'LeftEarbud', 'RightEarbud', 'SiliconeEarTip', 'SpeakerMesh', 'ChargingContact', 'USB_C_MetalRim']) assert.ok(model.getObjectByName(name), name)
  animateScene3D(model, camera, origin, target, data, 0, 8)
  assert.ok(Math.abs(model.getObjectByName('CaseLidPivot').rotation.x) < 1e-9)
  assert.equal(model.getObjectByName('RightEarbud').position.x, .73)
  animateScene3D(model, camera, origin, target, data, 8, 8)
  const raised = model.getObjectByName('RightEarbud').position.clone()
  assert.equal(raised.x, 2.05)
  assert.equal(earbudsClips(model).length, 2)
  assert.ok(model.getObjectByName('RightEarbud').position.equals(raised), 'GLB clips must preserve current viewer pose')
  setEarbudsColor(model, 'mint')
  assert.equal(model.getObjectByName('CaseBase').material.color.getHex(), 0xa8cdbc)
  assert.throws(() => parseScene3D(JSON.stringify({ ...data, product: { ...data.product, colorway: 'javascript:1' } })))
  assert.throws(() => parseScene3D(JSON.stringify({ ...data, product: { ...data.product, lidOpen: false, budsOut: true } })))
  disposeScene3D(model)
})

test('generic program scene parses without selecting any product recipe; parent rejects unsafe compiled data', async () => {
  const { validateCompiledScene } = await import('../src/features/canvas/model/scene3d-program-guard.ts')
  const data = parseScene3D(JSON.stringify({ format: 'hidata.scene3d.program.v1', title: 'Any subject', code: 'return new THREE.Group()' }))
  assert.equal(data.product, undefined); assert.ok(data.program)
  assert.throws(() => buildScene3D(data), /隔离环境/)
  const root = new THREE.Group(), geometry = new THREE.BufferGeometry().copy(new THREE.BoxGeometry())
  root.add(new THREE.Mesh(geometry, new THREE.MeshPhysicalMaterial()))
  const json = root.toJSON(); validateCompiledScene(json)
  assert.throws(() => validateCompiledScene({ ...json, images: [{ url: 'https://example.com/tracking.png' }] }))
  assert.throws(() => validateCompiledScene({ ...json, geometries: [{ type: 'SphereGeometry', radius: 1, widthSegments: 1000000 }] }))
  assert.throws(() => validateCompiledScene({ ...json, animations: [{ tracks: [{ name: '__proto__.anything', type: 'vector', times: [0], values: [1, 2, 3] }] }] }))
  disposeScene3D(root)
})
