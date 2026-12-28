import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { buildEarbudsProduct, type EarbudsProduct } from './scene3d-earbuds.ts'

export type Scene3D = {
  format: 'hidata.scene3d.v1' | 'hidata.scene3d.program.v1'; title: string; objects: Record<string, any>[]
  camera?: { position: number[]; target: number[]; fov: number }
  environment: { background: string; ground: boolean; fog: number; exposure: number }
  animation: { duration: number; orbit: number }
  program?: string
  product?: EarbudsProduct
}
const fail = (): never => { throw new Error('3D 场景数据不完整或超出限制，请重新生成') }
const number = (v: unknown, fallback: number, min = -10000, max = 10000): number => {
  if (v === undefined) return fallback
  if (typeof v !== 'number' || !Number.isFinite(v) || v < min || v > max) return fail()
  return v
}
const vector = (v: unknown, fallback: number[], min = -10000): number[] => {
  if (v === undefined) return fallback
  if (!Array.isArray(v) || v.length !== fallback.length) return fail()
  return v.map(n => number(n, 0, min))
}
const color = (v: unknown, fallback: string) => {
  if (v === undefined) return fallback
  if (typeof v !== 'string' || !/^#[0-9a-f]{6}$/i.test(v)) return fail()
  return v
}
export const parseScene3D = (text: string): Scene3D => {
  if (text.length > 4_000_000) return fail()
  const value = JSON.parse(text.trim().replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, ''))
  const program = value?.format === 'hidata.scene3d.program.v1' ? value.code : undefined
  if (value?.format === 'hidata.scene3d.program.v1' && (typeof program !== 'string' || !program.trim() || program.length > 100_000)) return fail()
  const product = value?.product
  if (product && (product.type !== 'wireless-earbuds.v1' || !['cream', 'mint', 'graphite'].includes(product.colorway)
    || ['lidOpen', 'budsOut', 'animate'].some(key => typeof product[key] !== 'boolean') || (product.budsOut && !product.lidOpen))) return fail()
  if (!['hidata.scene3d.v1', 'hidata.scene3d.program.v1'].includes(value?.format) || (!program && !Array.isArray(value.objects))
    || (!program && !value.objects.length && !product) || (value.objects?.length || 0) > 400) return fail()
  return {
    format: value.format, title: String(value.title || '3D 模型').slice(0, 120), objects: value.objects || [], program,
    product: product ? { type: product.type, colorway: product.colorway, lidOpen: product.lidOpen, budsOut: product.budsOut, animate: product.animate } : undefined,
    camera: value.camera ? { position: vector(value.camera.position, [5, 3, 6]), target: vector(value.camera.target, [0, 0, 0]), fov: number(value.camera.fov, 38, 15, 90) } : undefined,
    environment: { background: color(value.environment?.background, '#202833'), ground: value.environment?.ground === true,
      fog: number(value.environment?.fog, 0, 0, 1), exposure: number(value.environment?.exposure, 1, .1, 3) },
    animation: { duration: number(value.animation?.duration, 8, 1, 30), orbit: number(value.animation?.orbit, 35, -360, 360) }
  }
}

// Explicit constructors only: generated data cannot execute code or fetch URLs.
export const buildScene3D = (data: Scene3D): THREE.Group => {
  if (data.program) throw new Error('建模程序必须在隔离环境中构建')
  const group = data.product ? buildEarbudsProduct(data.product) : new THREE.Group()
  group.name = data.title
  let vertices = 0
  try {
    for (const object of data.objects) {
      if (!object || typeof object !== 'object' || !object.geometry) return fail()
      const g = object.geometry
      const size = (key: string, fallback = 1) => number(g[key], fallback, .0001)
      let geometry: THREE.BufferGeometry
      switch (g.type) {
        case 'box': geometry = new THREE.BoxGeometry(size('width'), size('height'), size('depth')); break
        case 'roundedBox': geometry = new RoundedBoxGeometry(size('width'), size('height'), size('depth'), 6, size('radius', .1)); break
        case 'icosahedron': geometry = new THREE.IcosahedronGeometry(size('radius', 1), 2); break
        case 'capsule': geometry = new THREE.CapsuleGeometry(size('radius', .3), size('length', 1), 8, 24); break
        case 'sphere': geometry = new THREE.SphereGeometry(size('radius', .5), 32, 20); break
        case 'cylinder': {
          const top = number(g.radiusTop, .5, 0), bottom = number(g.radiusBottom, .5, 0)
          if (top + bottom <= 0) return fail()
          geometry = new THREE.CylinderGeometry(top, bottom, size('height'), 40); break
        }
        case 'cone': geometry = new THREE.ConeGeometry(size('radius', .5), size('height'), 40); break
        case 'torus': geometry = new THREE.TorusGeometry(size('radius'), size('tube', .15), 16, 64, number(g.arc, Math.PI * 2, .001, Math.PI * 2)); break
        case 'lathe': {
          if (!Array.isArray(g.points) || g.points.length < 2 || g.points.length > 128) return fail()
          geometry = new THREE.LatheGeometry(g.points.map((p: unknown) => {
            const [r = 0, y = 0] = vector(p, [0, 0]); if (r < 0) return fail(); return new THREE.Vector2(r, y)
          }), 48); break
        }
        case 'tube': {
          if (!Array.isArray(g.points) || g.points.length < 2 || g.points.length > 128) return fail()
          const points = g.points.map((p: unknown) => new THREE.Vector3().fromArray(vector(p, [0, 0, 0])))
          geometry = new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points, g.closed === true), 64, size('radius', .05), 12, g.closed === true); break
        }
        case 'extrude': {
          if (!Array.isArray(g.points) || g.points.length < 3 || g.points.length > 128) return fail()
          const points = g.points.map((p: unknown) => new THREE.Vector2().fromArray(vector(p, [0, 0])))
          geometry = new THREE.ExtrudeGeometry(new THREE.Shape(points), { depth: size('depth', .2), bevelEnabled: false }); break
        }
        case 'mesh': {
          if (!Array.isArray(g.vertices) || g.vertices.length < 9 || g.vertices.length % 3 || (vertices += g.vertices.length / 3) > 30000
            || !Array.isArray(g.indices) || !g.indices.length || g.indices.length % 3 || g.indices.length > 180000) return fail()
          const positions = g.vertices.map((n: unknown) => number(n, 0))
          const indices = g.indices.map((n: unknown) => { const i = number(n, 0, 0, positions.length / 3 - 1); if (!Number.isInteger(i)) return fail(); return i })
          geometry = new THREE.BufferGeometry()
          geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3)); geometry.setIndex(indices); geometry.computeVertexNormals(); break
        }
        default: return fail()
      }
      // Track immediately so validation failures dispose the current geometry.
      const mesh = new THREE.Mesh(geometry, new THREE.MeshPhysicalMaterial())
      group.add(mesh)
      const m = object.material || {}
      mesh.material.color.set(color(m.color, '#86b5b0'))
      mesh.material.roughness = number(m.roughness, .5, 0, 1)
      mesh.material.metalness = number(m.metalness, 0, 0, 1)
      mesh.material.opacity = number(m.opacity, 1, 0, 1)
      mesh.material.transparent = mesh.material.opacity < 1
      mesh.material.side = THREE.DoubleSide
      mesh.material.emissive.set(color(m.emissive, '#000000'))
      mesh.material.emissiveIntensity = number(m.emissiveIntensity, 0, 0, 5)
      mesh.material.flatShading = m.flatShading === true
      mesh.material.clearcoat = number(m.clearcoat, 0, 0, 1)
      mesh.material.clearcoatRoughness = number(m.clearcoatRoughness, .5, 0, 1)
      mesh.material.sheen = number(m.sheen, 0, 0, 1)
      mesh.castShadow = mesh.receiveShadow = true
      mesh.name = String(object.name || g.type).slice(0, 120)
      mesh.position.fromArray(vector(object.position, [0, 0, 0]))
      const r = vector(object.rotation, [0, 0, 0]); mesh.rotation.set(r[0]!, r[1]!, r[2]!)
      mesh.scale.fromArray(vector(object.scale, [1, 1, 1], .0001))
      const motion = object.animation || {}
      mesh.userData.motion = {
        rotate: vector(motion.rotate, [0, 0, 0]),
        amplitude: number(motion.float?.amplitude, 0, 0, 100),
        period: number(motion.float?.period, 4, .1, 120),
        axis: vector(motion.float?.axis, [0, 1, 0]),
        phase: number(motion.float?.phase, 0),
        position: mesh.position.toArray(), rotation: [mesh.rotation.x, mesh.rotation.y, mesh.rotation.z]
      }
    }
    group.updateMatrixWorld(true)
    const bounds = new THREE.Box3().setFromObject(group)
    if (bounds.isEmpty() || !Number.isFinite(bounds.getSize(new THREE.Vector3()).length()) || bounds.getSize(new THREE.Vector3()).length() < .0001) return fail()
    return group
  } catch (error) { disposeScene3D(group); throw error }
}
export const disposeScene3D = (group: THREE.Object3D) => {
  const geometries = new Set<THREE.BufferGeometry>(), materials = new Set<THREE.Material>(), textures = new Set<THREE.Texture>()
  group.traverse(object => { if (object instanceof THREE.Mesh) { geometries.add(object.geometry); [object.material].flat().forEach(m => materials.add(m)) } })
  materials.forEach(material => { Object.values(material).forEach(value => { if (value instanceof THREE.Texture) textures.add(value) }); material.dispose() })
  geometries.forEach(geometry => geometry.dispose()); textures.forEach(texture => texture.dispose())
}
