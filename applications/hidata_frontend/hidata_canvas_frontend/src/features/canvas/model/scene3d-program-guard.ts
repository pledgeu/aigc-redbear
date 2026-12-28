// Check again in the parent: generated worker code can post arbitrary messages.
export const validateCompiledScene = (value: any): void => {
  const fail = (): never => { throw new Error('模型超过几何/纹理预算或包含不支持的外部资源，请修正建模程序') }
  if (!value || typeof value !== 'object' || JSON.stringify(value).length > 30_000_000) return fail()
  const numbers = (array: unknown, max: number) => {
    if (!Array.isArray(array) || array.length > max || !array.every(n => typeof n === 'number' && Number.isFinite(n) && Math.abs(n) <= 10_000_000)) fail()
  }
  const uuid = (id: unknown) => typeof id === 'string' && /^[0-9a-f-]{36}$/i.test(id)
  let vertices = 0, nodes = 0, pixels = 0, keys = 0
  if (!Array.isArray(value.geometries) || value.geometries.length > 1200 || !Array.isArray(value.materials) || value.materials.length > 1200) return fail()
  for (const geo of value.geometries) {
    if (!uuid(geo.uuid) || geo.type !== 'BufferGeometry' || !geo.data?.attributes?.position) return fail()
    if (Object.keys(geo.data.attributes).some(name => !['position', 'normal', 'uv', 'uv1', 'uv2', 'uv3', 'color', 'tangent'].includes(name)) || geo.data.attributes.position.itemSize !== 3) return fail()
    for (const attr of Object.values(geo.data.attributes) as any[]) {
      if (!['Float32Array', 'Uint8Array', 'Uint16Array', 'Uint32Array', 'Int16Array'].includes(attr.type) || !Number.isInteger(attr.itemSize) || attr.itemSize < 1 || attr.itemSize > 4) return fail()
      numbers(attr.array, 2_400_000)
    }
    const positions = geo.data.attributes.position.array
    if (positions.length % 3 || (vertices += positions.length / 3) > 600_000) return fail()
    if (geo.data.index) {
      const indices = geo.data.index.array; numbers(indices, 3_600_000)
      if (!['Uint16Array', 'Uint32Array'].includes(geo.data.index.type) || !indices.every((n: number) => Number.isInteger(n) && n >= 0 && n < positions.length / 3)) return fail()
    }
    if (geo.data.morphAttributes && Object.keys(geo.data.morphAttributes).length) return fail()
  }
  const allowedMaterials = ['MeshStandardMaterial', 'MeshPhysicalMaterial', 'MeshBasicMaterial']
  for (const m of value.materials) if (!uuid(m.uuid) || !allowedMaterials.includes(m.type) || m.userData || m.onBeforeCompile || m.vertexShader || m.fragmentShader) return fail()
  if ((value.textures?.length || 0) > 64 || (value.images?.length || 0) > 64) return fail()
  for (const texture of value.textures || []) if (!uuid(texture.uuid) || !uuid(texture.image)) return fail()
  for (const image of value.images || []) {
    if (!uuid(image.uuid)) return fail()
    const data = image.url
    if (!data || typeof data !== 'object' || !Number.isInteger(data.width) || !Number.isInteger(data.height) || data.width < 1 || data.height < 1 || data.width > 2048 || data.height > 2048
      || (pixels += data.width * data.height) > 4_194_304 || !['Uint8Array', 'Uint8ClampedArray', 'Float32Array'].includes(data.type)) return fail()
    numbers(data.data, data.width * data.height * 4)
    if (data.data.length !== data.width * data.height * 4) return fail()
  }
  const visit = (node: any, depth: number) => {
    if (!node || !uuid(node.uuid) || ++nodes > 1200 || depth > 32 || !['Group', 'Mesh'].includes(node.type) || node.userData || node.animations?.length > 32) return fail()
    if (node.matrix) numbers(node.matrix, 16)
    if (node.children && !Array.isArray(node.children)) return fail()
    for (const child of node.children || []) visit(child, depth + 1)
  }
  visit(value.object, 0)
  for (const clip of value.animations || []) {
    if (!Array.isArray(clip.tracks) || clip.tracks.length > 256) return fail()
    for (const track of clip.tracks) {
      if (!/^[A-Za-z0-9_-]+\.(position|quaternion|scale)$/.test(track.name) || !['vector', 'quaternion'].includes(track.type)) return fail()
      numbers(track.times, 4096); numbers(track.values, 16384)
      if ((keys += track.values.length) > 100_000 || track.values.length !== track.times.length * (track.type === 'quaternion' ? 4 : 3)) return fail()
    }
  }
}
