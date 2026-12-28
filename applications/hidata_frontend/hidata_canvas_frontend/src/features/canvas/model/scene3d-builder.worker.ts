import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { ParametricGeometry } from 'three/addons/geometries/ParametricGeometry.js'
import { ConvexGeometry } from 'three/addons/geometries/ConvexGeometry.js'
import { mergeGeometries, mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js'
import { validateCompiledScene } from './scene3d-program-guard'

self.onmessage = event => {
  try {
    const code = event.data?.code
    if (typeof code !== 'string' || code.length > 100_000) throw new Error('建模程序为空或超过长度限制')
    // This file runs ONLY in the opaque, network-disabled iframe's Worker.
    const root = new Function('THREE', 'RoundedBoxGeometry', 'mergeGeometries', 'mergeVertices', '"use strict";\n' + code)(Object.freeze({ ...THREE, RoundedBoxGeometry, ParametricGeometry, ConvexGeometry }), RoundedBoxGeometry, mergeGeometries, mergeVertices)
    if (!(root instanceof THREE.Group)) throw new Error('建模程序必须 return 一个 THREE.Group')
    let meshes = 0, vertices = 0
    root.traverse((object: THREE.Object3D) => {
      object.userData = {}
      if (!(object instanceof THREE.Group) && !(object instanceof THREE.Mesh)) throw new Error('场景只允许 Group 和 Mesh，不能包含相机、灯光或脚本')
      if (!(object instanceof THREE.Mesh)) return
      if (++meshes > 1200 || (vertices += object.geometry.attributes.position?.count || 0) > 600_000) throw new Error('模型超过1200个网格或60万顶点预算')
      // Convert every constructor to bounded vertex data before it reaches the app.
      object.geometry = new THREE.BufferGeometry().copy(object.geometry)
      for (const material of [object.material].flat()) {
        material.userData = {}
        if (!['MeshStandardMaterial', 'MeshPhysicalMaterial', 'MeshBasicMaterial'].includes(material.type)) throw new Error('请使用物理材质，不能使用自定义着色器')
      }
      object.castShadow = object.receiveShadow = true
    })
    if (!meshes) throw new Error('建模程序没有创建可见网格')
    root.updateMatrixWorld(true)
    const result = root.toJSON(); validateCompiledScene(result)
    self.postMessage({ ok: true, result })
  } catch (error) { self.postMessage({ ok: false, error: error instanceof Error ? error.message : '建模程序执行失败' }) }
}
