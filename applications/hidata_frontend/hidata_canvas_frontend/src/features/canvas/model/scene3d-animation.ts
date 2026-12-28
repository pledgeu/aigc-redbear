import * as THREE from 'three'
import type { Scene3D } from './scene3d'
import { setEarbudsState } from './scene3d-earbuds.ts'

/** Apply from the saved base transforms, so seeking and exports are repeatable. */
export const animateScene3D = (model: THREE.Group, camera: THREE.PerspectiveCamera, origin: THREE.Vector3, target: THREE.Vector3, scene: Scene3D, seconds: number, duration: number) => {
  if (scene.product) {
    const p = scene.product, t = Math.max(0, Math.min(1, seconds / duration))
    // Product film: closed hero -> open lid -> separate buds -> hold details.
    const open = p.animate ? THREE.MathUtils.smoothstep(t, .08, .34) : Number(p.lidOpen)
    const out = p.animate ? THREE.MathUtils.smoothstep(t, .36, .64) : Number(p.budsOut)
    setEarbudsState(model, open, out)
  }
  for (const mesh of model.children) {
    const m = mesh.userData.motion
    if (!m) continue
    mesh.rotation.set(m.rotation[0] + m.rotate[0] * seconds, m.rotation[1] + m.rotate[1] * seconds, m.rotation[2] + m.rotate[2] * seconds)
    mesh.position.fromArray(m.position).addScaledVector(new THREE.Vector3().fromArray(m.axis), m.amplitude * Math.sin(seconds * Math.PI * 2 / m.period + m.phase))
  }
  camera.position.copy(origin).sub(target).applyAxisAngle(new THREE.Vector3(0, 1, 0), scene.animation.orbit * Math.PI / 180 * seconds / duration).add(target)
  camera.lookAt(target)
}
