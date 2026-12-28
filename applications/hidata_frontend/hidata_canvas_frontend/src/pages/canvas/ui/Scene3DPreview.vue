<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElIcon } from 'element-plus'
import { Box, Close, Download, RefreshLeft, VideoCamera, View } from '@element-plus/icons-vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { buildScene3D, disposeScene3D, parseScene3D, type Scene3D } from '../../../features/canvas/model/scene3d'
import { compileScene3DProgram } from '../../../features/canvas/model/scene3d-program'
import { animateScene3D } from '../../../features/canvas/model/scene3d-animation'
import { earbudsPalettes, setEarbudsColor, setEarbudsState, earbudsDetailPoint, earbudsClips, type EarbudsColor } from '../../../features/canvas/model/scene3d-earbuds'
import { exportScene3DGlb } from '../../../features/canvas/model/scene3d-export'

const props = withDefaults(defineProps<{
  text: string; active: boolean; busy: boolean; error?: string
  mode?: 'make' | 'modeling'; duration?: number; readonly?: boolean
  toolbarStyle?: Record<string, string>; uiScale?: number
  publishVideo?: (file: File, generationKey: string, mediaDuration: number) => Promise<void>
  repair?: (error: string) => Promise<void>
  autoVideo?: boolean; generationKey?: string; savedVideoKey?: string
}>(), { mode: 'make', duration: 8, uiScale: 1 })
const host = ref<HTMLDivElement>(), shell = ref<HTMLDivElement>()
const preview = ref(''), error = ref(''), actionError = ref(''), title = ref('3D Make')
const exporting = ref(false), recording = ref(false), publishing = ref(false), playing = ref(false)
const progress = ref(0), time = ref(0), videoUrl = ref(''), videoSaved = ref(false), view = ref<'scene' | 'video'>('scene')
const ready = ref(false), compiling = ref(false), repairing = ref(false)
let attemptedAutoKey = ''
const autoPending = computed(() => props.autoVideo && props.mode === 'make' && props.generationKey && props.savedVideoKey !== props.generationKey)
const productReady = ref(false), productColor = ref<EarbudsColor>('cream'), lidOpen = ref(true), budsOut = ref(true)
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene | undefined, model: THREE.Group | undefined
let compilerAbort: AbortController | undefined, mixer: THREE.AnimationMixer | undefined
let controls: OrbitControls | undefined, camera: THREE.PerspectiveCamera | undefined, observer: ResizeObserver | undefined
let data: Scene3D | undefined, environment: THREE.WebGLRenderTarget | undefined, ground: THREE.Mesh | undefined
let studioExtras: THREE.Group | undefined
let filmGenerationKey = '', filmDuration = 8
let recorder: MediaRecorder | undefined, stream: MediaStream | undefined, film: File | undefined
let revision = 0, frame = 0, exportCancelled = false, playingStart = 0, playingOffset = 0
const cameraOrigin = new THREE.Vector3(), cameraTarget = new THREE.Vector3()
const duration = () => Math.max(1, Math.min(30, Number(props.duration) || 8))
const draw = () => {
  if (studioExtras && model) for (const shadow of studioExtras.children) {
    const bud = model.getObjectByName(shadow.userData.budName)
    if (!bud) continue
    shadow.position.x = bud.position.x; shadow.position.z = bud.position.z
    const out = THREE.MathUtils.clamp((Math.abs(bud.position.x) - .73) / 1.32, 0, 1)
    ;((shadow as THREE.Mesh).material as THREE.MeshBasicMaterial).opacity = .14 * out
  }
  if (renderer && scene && camera) renderer.render(scene, camera)
}
const pose = (seconds: number) => {
  if (!model || !camera || !data) return
  if (mixer) { model.animations.forEach(clip => { const action = mixer!.clipAction(clip); action.clampWhenFinished = true; action.reset().setLoop(THREE.LoopOnce, 1).play() }); mixer.setTime(seconds) }
  animateScene3D(model, camera, cameraOrigin, cameraTarget, data, seconds, duration())
  time.value = seconds; draw()
}
const stopPlayback = () => { playing.value = false; cancelAnimationFrame(frame) }
const tickPlayback = (now: number) => {
  if (!playing.value) return
  pose(((now - playingStart) / 1000 + playingOffset) % duration())
  frame = requestAnimationFrame(tickPlayback)
}
const togglePlayback = () => {
  if (recording.value || !ready.value) return
  if (playing.value) { stopPlayback(); return }
  playingOffset = time.value; playingStart = performance.now(); playing.value = true
  frame = requestAnimationFrame(tickPlayback)
}
const clearVideo = () => {
  if (videoUrl.value) URL.revokeObjectURL(videoUrl.value)
  videoUrl.value = ''; videoSaved.value = false; film = undefined; view.value = 'scene'
}
const cancelRecording = () => {
  exportCancelled = true; cancelAnimationFrame(frame)
  if (recorder?.state === 'recording') recorder.stop()
  stream?.getTracks().forEach(track => track.stop())
}
const cleanup = () => {
  compilerAbort?.abort(); compilerAbort = undefined; compiling.value = false
  mixer?.stopAllAction(); if (model) mixer?.uncacheRoot(model); mixer = undefined
  ready.value = false; productReady.value = false; stopPlayback(); cancelRecording()
  observer?.disconnect(); observer = undefined
  controls?.dispose(); controls = undefined
  if (model) disposeScene3D(model)
  if (studioExtras) disposeScene3D(studioExtras)
  studioExtras = undefined
  if (ground) { ground.geometry.dispose(); (ground.material as THREE.Material).dispose() }
  scene?.traverse(object => { if (object instanceof THREE.DirectionalLight) object.shadow.dispose() })
  ground = undefined; model = undefined; environment?.dispose(); environment = undefined
  if (renderer) { renderer.dispose(); renderer.forceContextLoss(); renderer.domElement.remove() }
  renderer = undefined; scene = undefined; camera = undefined
}
const rememberCamera = () => {
  if (camera && controls) { cameraOrigin.copy(camera.position); cameraTarget.copy(controls.target) }
}
const reset = () => {
  if (!model || !camera || !controls) return
  stopPlayback(); time.value = 0
  const bounds = new THREE.Box3().setFromObject(model), center = bounds.getCenter(new THREE.Vector3())
  const radius = Math.max(.001, bounds.getSize(new THREE.Vector3()).length() / 2)
  const fov = Math.min(camera.fov * Math.PI / 180, 2 * Math.atan(Math.tan(camera.fov * Math.PI / 360) * camera.aspect))
  const distance = radius / Math.sin(fov / 2) * 1.12
  controls.target.copy(center)
  camera.position.copy(center).add(new THREE.Vector3(1, .65, 1.25).normalize().multiplyScalar(distance))
  if (data?.camera) { camera.position.fromArray(data.camera.position); controls.target.fromArray(data.camera.target) }
  camera.near = Math.max(.00001, radius / 1000); camera.far = Math.max(distance, camera.position.distanceTo(controls.target)) + radius * 100
  camera.updateProjectionMatrix(); controls.maxDistance = radius * 30; controls.minDistance = radius * .15
  controls.update(); rememberCamera(); pose(0)
  if (data?.product) {
    setEarbudsState(model, Number(data.product.lidOpen), Number(data.product.budsOut))
    lidOpen.value = data.product.lidOpen; budsOut.value = data.product.budsOut; draw()
  }
}
const changeProductColor = (color: EarbudsColor) => {
  if (!model || recording.value) return
  productColor.value = color; setEarbudsColor(model, color); draw()
}
const changeProductState = (kind: 'lid' | 'buds') => {
  if (!model || recording.value) return
  stopPlayback()
  if (kind === 'lid') { lidOpen.value = !lidOpen.value; if (!lidOpen.value) budsOut.value = false }
  else { budsOut.value = !budsOut.value; if (budsOut.value) lidOpen.value = true }
  const startOpen = -model.getObjectByName('CaseLidPivot')!.rotation.x / (Math.PI * .575)
  const startOut = (Math.abs(model.getObjectByName('RightEarbud')!.position.x) - .73) / 1.32
  const endOpen = Number(lidOpen.value), endOut = Number(budsOut.value), started = performance.now()
  const transition = (now: number) => {
    if (!model) return
    const t = THREE.MathUtils.smoothstep((now - started) / 800, 0, 1)
    // Dock the buds before closing the lid; open the lid before raising them.
    const opening = endOpen >= startOpen
    const lidT = opening ? Math.min(1, t * 1.6) : Math.max(0, t * 1.6 - .6)
    const budT = opening ? Math.max(0, t * 1.6 - .6) : Math.min(1, t * 1.6)
    setEarbudsState(model, THREE.MathUtils.lerp(startOpen, endOpen, lidT), THREE.MathUtils.lerp(startOut, endOut, budT)); draw()
    if (t < 1) frame = requestAnimationFrame(transition)
  }
  frame = requestAnimationFrame(transition)
}
const detailView = (detail: string) => {
  if (!model || !camera || !controls || recording.value) return
  if (detail === 'overview') { reset(); return }
  stopPlayback()
  if (detail !== 'usb') { lidOpen.value = budsOut.value = true; setEarbudsState(model, 1, 1) }
  const point = earbudsDetailPoint(model, detail)
  controls.target.copy(point)
  camera.position.copy(point).add(detail === 'mesh' ? new THREE.Vector3(.85, .45, 1.75) : detail === 'contacts' ? new THREE.Vector3(.7, .28, 1.45) : new THREE.Vector3(1.25, .43, 2.17))
  controls.update(); rememberCamera(); draw()
}
const resize = () => {
  if (!host.value || !renderer || !camera || recording.value) return
  const width = Math.max(1, host.value.clientWidth), height = Math.max(1, host.value.clientHeight)
  renderer.setSize(width, height); camera.aspect = width / height; camera.updateProjectionMatrix(); draw()
}
const initialize = async () => {
  const current = ++revision
  cleanup(); error.value = ''; actionError.value = ''
  if (!props.text.trim()) { preview.value = ''; return }
  if (!props.active && preview.value && !autoPending.value) return
  await nextTick()
  if (current !== revision || !host.value) return
  try {
    data = parseScene3D(props.text); title.value = data.title
    if (data.program) {
      compiling.value = true; compilerAbort = new AbortController()
      const compiled = await compileScene3DProgram(data.program, compilerAbort.signal)
      if (current !== revision) { disposeScene3D(compiled); return }
      model = compiled; compiling.value = false
      if (model.animations.length) mixer = new THREE.AnimationMixer(model)
    } else model = buildScene3D(data)
    productReady.value = !!data.product; productColor.value = data.product?.colorway || 'cream'
    scene = new THREE.Scene(); scene.background = new THREE.Color(data.environment.background); scene.add(model)
    if (data.environment.fog) scene.fog = new THREE.FogExp2(data.environment.background, data.environment.fog)
    const bounds = new THREE.Box3().setFromObject(model), size = Math.max(.1, bounds.getSize(new THREE.Vector3()).length())
    const center = bounds.getCenter(new THREE.Vector3())
    const studio = !!(data.product || data.program)
    scene.environmentIntensity = studio ? .78 : 1
    scene.add(new THREE.HemisphereLight(studio ? 0xf7fbff : 0xe7f3ff, studio ? 0x9ba69e : 0x54515d, studio ? .72 : 2))
    const key = new THREE.DirectionalLight(studio ? 0xfff2dc : 0xfff2df, studio ? 2.05 : 4)
    if (studio) key.position.set(-4, 8, 5); else key.position.copy(center).add(new THREE.Vector3(size, size * 1.5, size))
    scene.add(key); key.castShadow = true; key.shadow.mapSize.set(2048, 2048)
    key.shadow.camera.left = studio ? -5.5 : -size; key.shadow.camera.right = studio ? 5.5 : size
    key.shadow.camera.top = studio ? 5 : size; key.shadow.camera.bottom = studio ? -4 : -size
    key.shadow.camera.near = studio ? .5 : .01; key.shadow.camera.far = studio ? 22 : size * 8
    key.shadow.normalBias = studio ? .025 : 0; key.shadow.bias = studio ? -.00015 : -.0005
    if (!studio) key.target.position.copy(center); scene.add(key.target)
    const rim = new THREE.DirectionalLight(studio ? 0xdce9f5 : 0x9fbfff, studio ? .62 : 2)
    if (studio) rim.position.set(5, 3.5, -4); else rim.position.copy(center).add(new THREE.Vector3(-size, size / 2, -size))
    scene.add(rim)
    if (studio) { const bounce = new THREE.DirectionalLight(0xfffaf0, .18); bounce.position.set(0, -2, 3); scene.add(bounce) }
    if (data.environment.ground) {
      ground = new THREE.Mesh(new THREE.PlaneGeometry(studio ? 200 : size * 5, studio ? 200 : size * 5), new THREE.MeshStandardMaterial({ color: data.environment.background, roughness: studio ? 1 : .9 }))
      ground.rotation.x = -Math.PI / 2; ground.position.set(center.x, studio ? 0 : bounds.min.y - .005, center.z); ground.receiveShadow = true; scene.add(ground)
      if (data.product) {
        const canvas = document.createElement('canvas'); canvas.width = canvas.height = 256
        const ctx = canvas.getContext('2d')!, gradient = ctx.createRadialGradient(128, 128, 8, 128, 128, 124)
        gradient.addColorStop(0, 'rgba(32,43,37,.55)'); gradient.addColorStop(.42, 'rgba(32,43,37,.24)'); gradient.addColorStop(1, 'rgba(32,43,37,0)')
        ctx.fillStyle = gradient; ctx.fillRect(0, 0, 256, 256)
        const texture = new THREE.CanvasTexture(canvas); studioExtras = new THREE.Group()
        for (const [x, z, w, h, opacity] of [[0, .12, 5.2, 3.6, .34], [-2.05, .3, 1.65, 1.25, .14], [2.05, .3, 1.65, 1.25, .14]]) {
          const shadow = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: texture, transparent: true, opacity, depthWrite: false }))
          shadow.rotation.x = -Math.PI / 2; shadow.position.set(x!, .014, z!); shadow.renderOrder = 1; studioExtras.add(shadow)
          if (x) shadow.userData.budName = x < 0 ? 'LeftEarbud' : 'RightEarbud'
        }
        scene.add(studioExtras)
      }
    }
    renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2)); renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = data.environment.exposure
    renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap
    const pmrem = new THREE.PMREMGenerator(renderer), room = new RoomEnvironment()
    environment = pmrem.fromScene(room, .04); scene.environment = environment.texture; pmrem.dispose(); room.dispose()
    renderer.domElement.setAttribute('aria-label', '可旋转缩放的3D模型'); host.value.appendChild(renderer.domElement)
    camera = new THREE.PerspectiveCamera(data.camera?.fov || 38, 1, .01, 1000)
    controls = new OrbitControls(camera, renderer.domElement)
    controls.addEventListener('start', stopPlayback); controls.addEventListener('end', rememberCamera); controls.addEventListener('change', draw)
    observer = new ResizeObserver(resize); observer.observe(host.value); resize(); reset(); ready.value = true
    preview.value = renderer.domElement.toDataURL('image/png')
    if (autoPending.value && attemptedAutoKey !== props.generationKey && !props.busy && !props.readonly) {
      attemptedAutoKey = props.generationKey || ''
      requestAnimationFrame(() => { if (current === revision) void renderFilm() })
    } else if (!props.active) cleanup()
  } catch (e) { if (current !== revision) return; cleanup(); error.value = e instanceof Error ? e.message : '3D 预览失败' }
}
watch(() => [props.text, props.active, props.busy, props.generationKey], (values, previous) => {
  if (values[0] !== previous?.[0]) { preview.value = ''; clearVideo() }
  if (values[0] === previous?.[0] && values[3] === previous?.[3] && !props.busy && recording.value) return
  void initialize()
}, { immediate: true, flush: 'post' })
const onVisibility = () => { if (document.hidden && recording.value) cancelRecording() }
onMounted(() => document.addEventListener('visibilitychange', onVisibility))
onBeforeUnmount(() => { document.removeEventListener('visibilitychange', onVisibility); revision++; cleanup(); clearVideo() })
const downloadBlob = (blob: Blob, name: string) => {
  const url = URL.createObjectURL(blob), link = document.createElement('a'); link.href = url; link.download = name; link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
const filename = () => title.value.replace(/[\\/:*?"<>|]/g, '_')
const downloadModel = async () => {
  if (!model || exporting.value || recording.value) return
  stopPlayback(); pose(0); exporting.value = true; actionError.value = ''
  try {
    const animations = data?.product ? earbudsClips(model) : model.animations
    const exported = await exportScene3DGlb(model, animations)
    downloadBlob(new Blob([exported], { type: 'model/gltf-binary' }), filename() + '.glb')
  }
  catch (cause) {
    console.error('Scene3D GLB export failed', cause)
    actionError.value = cause instanceof Error && cause.message
      ? `GLB 导出失败：${cause.message}`
      : 'GLB 导出失败，请重试'
  }
  finally { exporting.value = false }
}
const publishFilm = async () => {
  if (!film || !props.publishVideo || publishing.value || props.readonly) return
  publishing.value = true; actionError.value = ''
  try { await props.publishVideo(film, filmGenerationKey, filmDuration); videoSaved.value = true }
  catch (e) { actionError.value = e instanceof Error ? e.message : '视频保存失败，可重试加入画布' }
  finally { publishing.value = false }
}
const renderFilm = async () => {
  if (!renderer || !camera || !model || recording.value || publishing.value || props.readonly) return
  if (typeof MediaRecorder === 'undefined' || !renderer.domElement.captureStream) { actionError.value = '当前浏览器不支持视频渲染，请使用 Chrome 或 Edge'; return }
  const mime = ['video/mp4;codecs=avc1.640028', 'video/mp4;codecs=avc1.420028', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm'].find(value => MediaRecorder.isTypeSupported(value))
  if (!mime) { actionError.value = '当前浏览器不支持视频编码'; return }
  stopPlayback(); clearVideo(); view.value = 'scene'; await nextTick()
  recording.value = true; exportCancelled = false; progress.value = 0; actionError.value = ''
  const current = revision
  const generationKey = props.generationKey || ''
  try {
    controls!.enabled = false
    renderer.setPixelRatio(1); renderer.setSize(1920, 1080); camera.aspect = 16 / 9; camera.updateProjectionMatrix(); pose(0)
    stream = renderer.domElement.captureStream(30)
    recorder = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 10_000_000 })
    const chunks: Blob[] = [], length = duration()
    const blob = await new Promise<Blob>((resolve, reject) => {
      recorder!.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
      recorder!.onerror = () => reject(new Error('视频编码失败，请重试'))
      recorder!.onstop = () => exportCancelled ? reject(new Error('视频渲染已取消，请保持节点选中后重试')) : resolve(new Blob(chunks, { type: mime }))
      recorder!.start(200)
      const started = performance.now()
      const tick = (now: number) => {
        const elapsed = Math.min(length, (now - started) / 1000)
        pose(elapsed); progress.value = Math.round(elapsed / length * 100)
        if (elapsed >= length) { recorder?.stop(); return }
        frame = requestAnimationFrame(tick)
      }
      frame = requestAnimationFrame(tick)
    })
    if (current !== revision || !blob.size) throw new Error('视频渲染中断，请重试')
    if ((props.generationKey || '') !== generationKey) throw new Error('模型已更新，请重新生成当前版本的视频')
    filmGenerationKey = generationKey; filmDuration = length
    film = new File([blob], filename() + (mime.startsWith('video/mp4') ? '.mp4' : '.webm'), { type: mime.split(';')[0] })
    videoUrl.value = URL.createObjectURL(film); view.value = 'video'
  } catch (e) { actionError.value = e instanceof Error ? e.message : '视频渲染失败' }
  finally {
    cancelAnimationFrame(frame); stream?.getTracks().forEach(track => track.stop()); stream = undefined; recorder = undefined
    recording.value = false
    if (controls) controls.enabled = true
    if (renderer) renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    resize()
    if (current === revision) {
      pose(0)
      if (model && data?.product) { setEarbudsState(model, Number(lidOpen.value), Number(budsOut.value)); draw() }
    }
  }
  if (film && !exportCancelled) await publishFilm()
  if (!props.active) cleanup()
}
const repairModel = async () => {
  if (!props.repair || !error.value || repairing.value || props.readonly) return
  repairing.value = true
  try { await props.repair(error.value) } catch (e) { actionError.value = e instanceof Error ? e.message : '修复提交失败，请重试' }
  finally { repairing.value = false }
}
const seek = (event: Event) => { stopPlayback(); pose(Number((event.target as HTMLInputElement).value)) }
const exitFullscreen = () => { void document.exitFullscreen().catch(() => {}) }
const fullscreen = () => { void shell.value?.requestFullscreen().catch(() => { actionError.value = '浏览器暂不支持全屏预览' }) }
</script>

<template>
  <div class="canvas-scene3d-node">
    <div v-if="active && text" class="tap-node-image-tools canvas-scene3d-tools" :style="{ ...toolbarStyle, '--image-feature-ui-scale': String(uiScale) }" role="toolbar" aria-label="3D 节点工具" @pointerdown.stop @mousedown.stop @click.stop>
      <button class="tap-image-tool-labeled" :disabled="!ready || recording" @click="fullscreen"><el-icon><View /></el-icon><span>预览</span></button>
      <button :disabled="!ready || recording || publishing" aria-label="重置3D视角" title="重置视角" @click="reset"><el-icon><RefreshLeft /></el-icon></button>
      <button class="tap-image-tool-labeled" :disabled="!ready || recording || exporting" @click="downloadModel"><el-icon><Download /></el-icon><span>GLB</span></button>
      <button v-if="videoUrl" class="tap-image-tool-labeled" @click="view = view === 'scene' ? 'video' : 'scene'"><el-icon><VideoCamera v-if="view === 'scene'" /><Box v-else /></el-icon><span>{{ view === 'scene' ? '查看视频' : '3D 场景' }}</span></button>
      <button v-if="film" class="tap-image-tool-labeled" @click="downloadBlob(film, film.name)"><el-icon><Download /></el-icon><span>下载视频</span></button>
      <button v-if="film && !videoSaved && !readonly" class="tap-image-tool-labeled" :disabled="publishing" @click="publishFilm">重试加入画布</button>
      <button v-if="mode === 'make' && !readonly" class="tap-image-tool-labeled" :disabled="!ready || recording || publishing || busy" @click="renderFilm"><el-icon><VideoCamera /></el-icon><span>{{ recording ? `${progress}%` : publishing ? '保存中…' : videoSaved ? '重新生成视频' : '生成视频' }}</span></button>
      <button v-if="recording" class="tap-image-tool-labeled" @click="cancelRecording">取消</button>
    </div>
    <div ref="shell" class="canvas-scene3d tap-empty-shell" :data-scene3d-ready="ready" :aria-label="title" @dblclick.stop>
      <button class="canvas-scene3d__exit" type="button" aria-label="退出3D预览" @pointerdown.stop @click.stop="exitFullscreen"><el-icon><Close /></el-icon></button>
      <div class="canvas-scene3d__stage" :class="{ 'is-recording': recording }">
        <div v-if="text && (active || !preview || autoPending || recording)" v-show="view === 'scene'" ref="host" class="canvas-scene3d__viewport" @pointerdown.stop @mousedown.stop @click.stop @wheel.stop />
        <video v-if="active && videoUrl && view === 'video'" class="canvas-scene3d__film" :src="videoUrl" controls loop playsinline aria-label="3D Make 渲染视频" @pointerdown.stop @click.stop />
        <img v-if="!active && preview" :src="preview" class="canvas-scene3d__poster" :alt="title + ' · 3D 模型预览'" />
        <div v-if="active && productReady && view === 'scene' && !recording" class="canvas-scene3d__product" aria-label="耳机产品控制" @pointerdown.stop @mousedown.stop @click.stop>
          <span>{{ earbudsPalettes[productColor].label }}</span>
          <div class="canvas-scene3d__swatches" role="group" aria-label="产品配色">
            <button v-for="(palette, key) in earbudsPalettes" :key="key" :aria-label="palette.label" :aria-pressed="productColor === key" :style="{ '--swatch': '#' + palette.shell.toString(16).padStart(6, '0') }" @click="changeProductColor(key)" />
          </div>
          <button :aria-pressed="lidOpen" @click="changeProductState('lid')">{{ lidOpen ? '合上盒盖' : '打开盒盖' }}</button>
          <button :aria-pressed="budsOut" @click="changeProductState('buds')">{{ budsOut ? '放回仓内' : '取出耳机' }}</button>
          <div class="canvas-scene3d__details" role="group" aria-label="产品细节视角">
            <button @click="detailView('overview')">全景</button><button @click="detailView('mesh')">扬声器网孔</button>
            <button @click="detailView('contacts')">充电触点</button><button @click="detailView('usb')">USB-C</button>
          </div>
        </div>
        <div v-if="!text" class="canvas-scene3d__empty" aria-label="等待生成3D场景"><el-icon><Box /></el-icon></div>
        <span v-if="compiling" class="canvas-scene3d__status" role="status">正在构建与检查3D模型…</span>
        <span v-else-if="busy" class="canvas-scene3d__status" role="status">正在生成场景与动画…</span>
        <span v-if="recording || publishing" class="canvas-scene3d__status" role="status">{{ publishing ? '正在保存视频到画布…' : `正在渲染视频 ${progress}% · 请保持当前页面可见` }}</span>
      </div>
      <div v-if="ready && active && view === 'scene' && mode === 'make'" class="canvas-scene3d__timeline" @pointerdown.stop @mousedown.stop @click.stop>
        <button :disabled="recording" :aria-label="playing ? '暂停3D动画' : '播放3D动画'" @click="togglePlayback">{{ playing ? 'Ⅱ' : '▶' }}</button>
        <input type="range" min="0" :max="duration()" step="0.01" :value="time" :disabled="recording" aria-label="3D动画时间轴" @input="seek" />
        <span>{{ time.toFixed(1) }} / {{ duration() }}s</span>
      </div>
      <p v-if="error || actionError || props.error" class="canvas-scene3d__error" role="alert">{{ error || actionError || props.error }}</p>
      <button v-if="error && repair && !readonly" class="canvas-scene3d__repair" :disabled="repairing || busy" @pointerdown.stop @click.stop="repairModel">{{ repairing || busy ? '正在修复…' : '让 Kimi 修复模型' }}</button>
      <details v-if="error && text" @pointerdown.stop @click.stop><summary>查看返回数据</summary><pre>{{ text }}</pre></details>
    </div>
  </div>
</template>

<style scoped>
.canvas-scene3d-node { position: relative; }
.canvas-scene3d.tap-empty-shell {
  width: 100%; height: 100%; box-sizing: border-box; min-height: 0;
  position: relative; display: flex; flex-direction: column; align-items: stretch;
  justify-content: flex-start; padding: 0; overflow: hidden;
  color: #eee; font-size: 16px; font-weight: 400;
}
.canvas-scene3d__stage { flex: 1; min-height: 0; position: relative; overflow: hidden; display: flex; }
.canvas-scene3d__viewport, .canvas-scene3d__poster, .canvas-scene3d__film { width: 100%; height: 100%; min-width: 0; object-fit: contain; flex: 1; }
.canvas-scene3d__viewport { touch-action: none; }
.canvas-scene3d__viewport :deep(canvas) { display: block; width: 100% !important; height: 100% !important; object-fit: contain; }
.canvas-scene3d__empty { flex: 1; display: grid; place-items: center; color: #ffffff26; }
.canvas-scene3d__empty .el-icon { font-size: 64px; }
.canvas-scene3d__status { position: absolute; left: 18px; bottom: 14px; background: #202020ed; padding: 8px 12px; border: 1px solid #ffffff24; border-radius: 8px; color: #ddd; font-size: 13px; pointer-events: none; }
.canvas-scene3d__timeline { display: flex; align-items: center; gap: 10px; padding: 10px 14px; background: #202020; font-size: 12px; }
.canvas-scene3d__timeline input { flex: 1; min-width: 0; accent-color: #ddd; }
.canvas-scene3d__timeline span { color: #999; font-variant-numeric: tabular-nums; white-space: nowrap; }
.canvas-scene3d__timeline button { display: grid; place-items: center; width: 30px; height: 30px; border: 0; border-radius: 7px; background: #ffffff0d; color: #eee; cursor: pointer; }
.canvas-scene3d__product { position: absolute; top: 16px; right: 16px; width: 196px; display: grid; gap: 8px; padding: 14px; border: 1px solid #ffffff20; border-radius: 16px; background: #202020e8; color: #eee; font-size: 12px; backdrop-filter: blur(14px); }
.canvas-scene3d__product > span { color: #bbb; }
.canvas-scene3d__product button { color: inherit; background: #ffffff0a; border: 1px solid #ffffff15; border-radius: 8px; padding: 8px 6px; cursor: pointer; font: inherit; }
.canvas-scene3d__swatches { display: flex; gap: 10px; padding: 4px 0; }
.canvas-scene3d__swatches button { width: 28px; height: 28px; border-radius: 50%; background: var(--swatch); border: 3px solid #202020; outline: 1px solid #ffffff20; }
.canvas-scene3d__swatches button[aria-pressed="true"] { outline: 2px solid #eee; }
.canvas-scene3d__details { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; padding-top: 6px; border-top: 1px solid #ffffff15; }
.canvas-scene3d:fullscreen .canvas-scene3d__product { top: 72px; right: 24px; }
.canvas-scene3d-tools > button:disabled { opacity: .4; cursor: not-allowed; }
.canvas-scene3d__error { color: #ffbcb1; padding: 0 16px; font-size: 13px; }
.canvas-scene3d__repair { margin: 0 16px 12px; padding: 8px 12px; color: #eee; background: #333; border: 1px solid #555; border-radius: 8px; cursor: pointer; }
.canvas-scene3d details { padding: 12px; }
.canvas-scene3d pre { max-height: 180px; overflow: auto; white-space: pre-wrap; }
.canvas-scene3d__exit { display: none; position: absolute; z-index: 2; top: 18px; right: 18px; width: 36px; height: 36px; place-items: center; border: 1px solid #ffffff24; border-radius: 50%; background: #202020db; color: #eee; cursor: pointer; }
.canvas-scene3d:fullscreen .canvas-scene3d__exit { display: grid; }
.canvas-scene3d:fullscreen { border-radius: 0; width: 100% !important; height: 100% !important; }
</style>
