import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js'

// Parametric reconstruction of the public Kimi wireless-earbuds example:
// https://bxonsxkwixyuk.ok.kimi.link/ . No remote assets or generated scripts.
export type EarbudsColor = 'cream' | 'mint' | 'graphite'
export type EarbudsProduct = { type: 'wireless-earbuds.v1'; colorway: EarbudsColor; lidOpen: boolean; budsOut: boolean; animate: boolean }
export const earbudsPalettes = {
  cream: { label: '奶油白', shell: 0xe9e5da, interior: 0xbcbdb5, silicone: 0xf2efe7 },
  mint: { label: '薄荷绿', shell: 0xa8cdbc, interior: 0x729889, silicone: 0xc4ddd1 },
  graphite: { label: '深灰色', shell: 0x414747, interior: 0x252b2c, silicone: 0x5b6461 }
} as const
const contour = (width: number, height: number, radius: number) => {
  const shape = new THREE.Shape(), x = -width / 2, y = -height / 2
  const r = Math.min(radius, width / 2, height / 2)
  shape.moveTo(x + r, y); shape.lineTo(x + width - r, y)
  shape.quadraticCurveTo(x + width, y, x + width, y + r); shape.lineTo(x + width, y + height - r)
  shape.quadraticCurveTo(x + width, y + height, x + width - r, y + height); shape.lineTo(x + r, y + height)
  shape.quadraticCurveTo(x, y + height, x, y + height - r); shape.lineTo(x, y + r)
  shape.quadraticCurveTo(x, y, x + r, y)
  return shape
}
const plate = (w: number, h: number, r: number, depth: number, hole?: [number, number, number]) => {
  const outline = contour(w, h, r)
  if (hole) outline.holes.push(contour(...hole))
  const geo = new THREE.ExtrudeGeometry(outline, { depth, bevelEnabled: !hole, bevelSize: Math.min(.012, depth * .35), bevelThickness: Math.min(.01, depth * .35), bevelSegments: 2, curveSegments: 16, steps: 1 })
  return geo.translate(0, 0, -depth / 2)
}
const shell = (w: number, h: number, d: number, radius: number, segments = 8) => {
  const bevel = Math.min(h * .24, .22)
  let geo = new THREE.ExtrudeGeometry(contour(w - bevel * 2, d - bevel * 2, Math.max(.08, radius - bevel)), {
    depth: Math.max(.01, h - bevel * 2), steps: 1, bevelEnabled: true, bevelThickness: bevel,
    bevelSize: bevel, bevelSegments: segments, curveSegments: 24
  })
  geo.translate(0, 0, -(h - bevel * 2) / 2); geo.rotateX(Math.PI / 2)
  // Weld before normal calculation so the shell reads as one continuous surface.
  geo = mergeVertices(geo, .0001) as THREE.ExtrudeGeometry
  const points = geo.attributes.position!
  for (let i = 0; i < points.count; i++) {
    const t = THREE.MathUtils.clamp(points.getY(i) / h + .5, 0, 1)
    points.setX(i, points.getX(i) * (.94 + .06 * THREE.MathUtils.smoothstep(t, 0, .82)))
    points.setZ(i, points.getZ(i) * (.965 + .035 * t))
  }
  geo.computeVertexNormals(); return geo
}
const add = (parent: THREE.Group, name: string, geo: THREE.BufferGeometry, material: THREE.Material, position: number[] = [0, 0, 0]) => {
  const mesh = new THREE.Mesh(geo, material); mesh.name = name
  mesh.castShadow = mesh.receiveShadow = true; mesh.position.fromArray(position); parent.add(mesh); return mesh
}
const cylinder = (r: number, height: number) => new THREE.CylinderGeometry(r, r, height, 48)
const speakerTexture = () => {
  // CPU-created data texture also works during headless geometry/export checks.
  const size = 256, pixels = new Uint8Array(size * size * 4)
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const row = Math.round(y / 10.5), dx = x - (Math.round((x - row % 2 * 5.25) / 10.5) * 10.5 + row % 2 * 5.25)
    const dy = y - row * 10.5, dot = dx * dx + dy * dy < 2.15 ** 2, offset = (y * size + x) * 4
    pixels.set(dot ? [111, 118, 112, 255] : [23, 26, 26, 255], offset)
  }
  const texture = new THREE.DataTexture(pixels, size, size, THREE.RGBAFormat)
  texture.colorSpace = THREE.SRGBColorSpace; texture.anisotropy = 4; texture.needsUpdate = true; return texture
}
export const buildEarbudsProduct = (product: EarbudsProduct): THREE.Group => {
  const root = new THREE.Group(); root.name = 'WirelessEarbudsProduct'
  const materials = {
    shell: new THREE.MeshPhysicalMaterial({ roughness: .5, clearcoat: .08, clearcoatRoughness: .72 }),
    interior: new THREE.MeshStandardMaterial({ roughness: .7 }),
    well: new THREE.MeshStandardMaterial({ roughness: .78 }),
    silicone: new THREE.MeshPhysicalMaterial({ roughness: .82, sheen: .15, sheenRoughness: .8 }),
    dark: new THREE.MeshStandardMaterial({ color: 0x151918, roughness: .6, metalness: .05 }),
    mesh: new THREE.MeshStandardMaterial({ map: speakerTexture(), roughness: .48, metalness: .55 }),
    metal: new THREE.MeshStandardMaterial({ color: 0xbfc4c0, roughness: .28, metalness: .88 }),
    gold: new THREE.MeshStandardMaterial({ color: 0xd9b76c, roughness: .24, metalness: .9 }),
    led: new THREE.MeshStandardMaterial({ color: 0x42c88e, emissive: 0x25b879, emissiveIntensity: 1.35, roughness: .25 })
  }
  const body = new THREE.Group(); body.name = 'ChargingCase'; root.add(body)
  add(body, 'CaseBase', shell(3.42, 1.2, 2.16, .79), materials.shell, [0, .65, 0])
  add(body, 'CaseSeam', plate(3.25, 2.01, .72, .026, [3.194, 1.954, .692]).rotateX(Math.PI / 2), materials.interior, [0, 1.225, 0])
  add(body, 'ChargingDeck', shell(3.12, .075, 1.86, .67, 5), materials.interior, [0, 1.225, 0])
  for (const side of [-1, 1]) {
    const well = new THREE.Group(); well.name = side < 0 ? 'LeftChargingWell' : 'RightChargingWell'; well.position.set(side * .73, 1.235, .03); body.add(well)
    const basin = add(well, 'WellBasin', new THREE.CylinderGeometry(.47, .39, .06, 64), materials.well); basin.scale.z = 1.18
    const rim = add(well, 'WellRim', new THREE.TorusGeometry(.48, .032, 12, 64).scale(1, 1.18, 1), materials.interior, [0, .035, 0]); rim.rotation.x = Math.PI / 2
    for (const x of [-.09, .09]) add(well, 'ChargingPin', cylinder(.035, .025), materials.gold, [x, .065, .06])
  }
  add(body, 'RearHinge', cylinder(.105, 1.28), materials.metal, [0, 1.28, -1.015]).rotation.z = Math.PI / 2
  for (const x of [-.73, .73]) add(body, 'HingeKnuckle', cylinder(.125, .24), materials.shell, [x, 1.28, -1.015]).rotation.z = Math.PI / 2
  add(body, 'IndicatorRecess', cylinder(.056, .018), materials.interior, [0, .89, 1.071]).rotation.x = Math.PI / 2
  const led = add(body, 'IndicatorLED', cylinder(.029, .022), materials.led, [0, .89, 1.085]); led.rotation.x = Math.PI / 2; led.castShadow = false
  add(body, 'USB_C_MetalRim', plate(.59, .22, .095, .018, [.49, .135, .058]), materials.metal, [0, .42, 1.071])
  add(body, 'USB_C_Recess', plate(.49, .135, .058, .018), materials.dark, [0, .42, 1.075])
  add(body, 'USB_C_Tongue', plate(.31, .038, .016, .02), materials.well, [0, .42, 1.088])
  const lid = new THREE.Group(); lid.name = 'CaseLidPivot'; lid.position.set(0, 1.265, -.92); body.add(lid)
  add(lid, 'CaseLid', shell(3.36, .56, 2.1, .79), materials.shell, [0, .25, .92])
  add(lid, 'LidInterior', shell(3.06, .065, 1.8, .66, 5), materials.interior, [0, -.045, .92])
  for (const side of [-1, 1]) {
    const inset = add(lid, 'LidEarbudInset', new THREE.CircleGeometry(.43, 48), materials.well, [side * .7, -.098, .88]); inset.rotation.x = Math.PI / 2; inset.scale.set(1, 1.18, 1)
  }
  for (const side of [-1, 1]) {
    const bud = new THREE.Group(); bud.name = side < 0 ? 'LeftEarbud' : 'RightEarbud'; root.add(bud)
    add(bud, 'EarbudStem', new RoundedBoxGeometry(.34, .82, .29, 6, .13), materials.shell, [0, .43, 0])
    add(bud, 'StemBottomCap', new RoundedBoxGeometry(.285, .055, .24, 4, .025), materials.metal, [0, .035, 0])
    const head = new THREE.SphereGeometry(.46, 64, 40), positions = head.attributes.position!
    for (let i = 0; i < positions.count; i++) {
      const x = positions.getX(i), y = positions.getY(i), z = positions.getZ(i), contour = 1 + .055 * Math.sin(y * 5 + side * .6) - .025 * Math.cos(z * 6)
      positions.setXYZ(i, x * .94 * contour, y * .84, z * .9 * contour)
    }
    head.computeVertexNormals(); add(bud, 'EarbudHead', head, materials.shell, [0, .94, 0])
    add(bud, 'StemMicrophone', plate(.115, .026, .012, .012), materials.dark, [0, .34, .15])
    for (const x of [-.083, .083]) add(bud, 'ChargingContact', cylinder(.033, .014), materials.gold, [x, .16, .151]).rotation.x = Math.PI / 2
    const nozzle = new THREE.Group(); nozzle.name = 'SiliconeNozzle'; nozzle.position.y = .94
    nozzle.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(-side * .62, .12, .78).normalize()); bud.add(nozzle)
    add(nozzle, 'AcousticNozzle', new THREE.CylinderGeometry(.17, .2, .43, 48), materials.shell, [0, .29, 0])
    const profile = [[.17, 0], [.235, .025], [.29, .105], [.315, .2], [.29, .295], [.235, .365], [.155, .415], [.12, .41], [.112, .36], [.118, .28], [.125, .17], [.12, .045], [.17, 0]]
    add(nozzle, 'SiliconeEarTip', new THREE.LatheGeometry(profile.map(p => new THREE.Vector2(p[0], p[1])), 64), materials.silicone, [0, .32, 0])
    const mesh = add(nozzle, 'SpeakerMesh', new THREE.CircleGeometry(.116, 48), materials.mesh, [0, .704, 0]); mesh.rotation.x = -Math.PI / 2; mesh.castShadow = false
    add(nozzle, 'SpeakerMeshRing', new THREE.TorusGeometry(.121, .012, 10, 48), materials.metal, [0, .708, 0]).rotation.x = -Math.PI / 2
  }
  setEarbudsColor(root, product.colorway); setEarbudsState(root, product.lidOpen ? 1 : 0, product.budsOut ? 1 : 0)
  return root
}
export const setEarbudsColor = (root: THREE.Group, color: EarbudsColor) => {
  const palette = earbudsPalettes[color]
  root.traverse(object => {
    if (!(object instanceof THREE.Mesh)) return
    const material = object.material as THREE.MeshStandardMaterial
    if (['CaseBase', 'CaseLid', 'HingeKnuckle', 'EarbudStem', 'EarbudHead', 'AcousticNozzle'].includes(object.name)) material.color.setHex(palette.shell)
    if (['CaseSeam', 'ChargingDeck', 'WellRim', 'IndicatorRecess', 'LidInterior'].includes(object.name)) material.color.setHex(palette.interior)
    if (['WellBasin', 'LidEarbudInset', 'USB_C_Tongue'].includes(object.name)) material.color.setHex(palette.interior).multiplyScalar(color === 'graphite' ? .48 : .58)
    if (object.name === 'SiliconeEarTip') material.color.setHex(palette.silicone)
  })
}
export const setEarbudsState = (root: THREE.Group, open: number, out: number) => {
  const lid = root.getObjectByName('CaseLidPivot'); if (lid) lid.rotation.x = -Math.PI * .575 * open
  for (const side of [-1, 1]) {
    const bud = root.getObjectByName(side < 0 ? 'LeftEarbud' : 'RightEarbud'); if (!bud) continue
    bud.position.lerpVectors(new THREE.Vector3(side * .73, .5, .04), new THREE.Vector3(side * 2.05, side < 0 ? .96 : 1.02, side < 0 ? .34 : .26), out)
    const docked = new THREE.Quaternion().setFromEuler(new THREE.Euler(.03, side * .15, side * .05))
    const raised = new THREE.Quaternion().setFromEuler(new THREE.Euler(side < 0 ? -.1 : -.08, side * .28, -side * .14))
    bud.quaternion.slerpQuaternions(docked, raised, out)
  }
  root.updateMatrixWorld(true)
}
export const earbudsClips = (root: THREE.Group) => {
  const lid = root.getObjectByName('CaseLidPivot')!, left = root.getObjectByName('LeftEarbud')!, right = root.getObjectByName('RightEarbud')!
  const saved = [lid, left, right].map(part => ({ part, position: part.position.clone(), quaternion: part.quaternion.clone() }))
  setEarbudsState(root, 0, 0)
  const closed = lid.quaternion.toArray(), start = [left, right].map(bud => ({ position: bud.position.toArray(), rotation: bud.quaternion.toArray() }))
  setEarbudsState(root, 1, 1)
  const clips = [new THREE.AnimationClip('OpenCase', 1.2, [new THREE.QuaternionKeyframeTrack('CaseLidPivot.quaternion', [0, 1.2], [...closed, ...lid.quaternion.toArray()])]),
    new THREE.AnimationClip('RemoveEarbuds', 1.4, [left, right].flatMap((bud, index) => [
      new THREE.VectorKeyframeTrack(`${bud.name}.position`, [0, 1.4], [...start[index]!.position, ...bud.position.toArray()]),
      new THREE.QuaternionKeyframeTrack(`${bud.name}.quaternion`, [0, 1.4], [...start[index]!.rotation, ...bud.quaternion.toArray()])]))]
  saved.forEach(({ part, position, quaternion }) => { part.position.copy(position); part.quaternion.copy(quaternion) }); root.updateMatrixWorld(true)
  return clips
}
export const earbudsDetailPoint = (root: THREE.Group, detail: string) => {
  root.updateMatrixWorld(true)
  if (detail === 'usb') return new THREE.Vector3(0, .43, 1.08)
  return root.getObjectByName('RightEarbud')!.localToWorld(detail === 'mesh' ? new THREE.Vector3(-.36, 1.2, .55) : new THREE.Vector3(0, .18, .16))
}
