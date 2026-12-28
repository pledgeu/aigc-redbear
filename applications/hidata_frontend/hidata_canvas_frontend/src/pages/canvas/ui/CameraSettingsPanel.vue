<template>
  <Teleport to="body">
    <dialog ref="panel" class="camera-panel" aria-label="摄像机设置" @cancel.prevent="emit('close')"
      @click.self="emit('close')" @pointerdown.stop @mousedown.stop @wheel.stop @keydown.stop>
      <section>
        <header>
          <h2>相机控制</h2>
          <button class="save" type="button" @click="emit('close')">保存</button>
        </header>
        <div class="columns">
          <div v-for="field in cameraFields" :key="field.key" class="column">
            <div class="reel" @wheel.prevent="scrollReel(field, $event)" @keydown.up.prevent="step(field, -1)" @keydown.down.prevent="step(field, 1)"
              @keydown.left.prevent="step(field, -1)" @keydown.right.prevent="step(field, 1)">
              <div class="track">
                <button v-for="offset in offsets" :key="offset" type="button" class="frame"
                  :class="{ current: offset === 0 }" :tabindex="offset === 0 ? 0 : -1"
                  :aria-label="offset === 0 ? '选择' + field.label : (offset < 0 ? '前一项' : '后一项') + field.label"
                  :aria-expanded="offset === 0 ? expanded === field.key : undefined"
                  :disabled="offset !== 0 && !valueAt(field, offset)"
                  @click="offset ? step(field, offset) : openChoices(field.key)">
                  <span v-if="sprite(field, valueAt(field, offset))" class="equipment"
                    :style="sprite(field, valueAt(field, offset))" aria-hidden="true"></span>
                  <strong v-else>{{ displayValue(valueAt(field, offset)) }}</strong>
                  <small v-if="offset === 0 && field.key === 'body' && selection.body"
                    class="stock">{{ filmBodies.has(selection.body) ? 'FILM' : 'DIGITAL' }}</small>
                </button>
              </div>
              <button class="arrow prev" type="button" :aria-label="'上一个' + field.label" @click="step(field, -1)"></button>
              <button class="arrow next" type="button" :aria-label="'下一个' + field.label" @click="step(field, 1)"></button>
            </div>
            <span class="caption">{{ displayValue(selection[field.key]) || '不指定' }}</span>
          </div>
        </div>
        <div v-if="openField" class="choices" role="group" :aria-label="openField.label + '选项'">
          <button v-for="option in [...openField.options, ...additionalCameraOptions[openField.key], '']" :key="option"
            type="button" :aria-pressed="selection[openField.key] === option"
            @click="choose(openField.key, option)">{{ option || '不指定' }}</button>
        </div>
        <footer><button class="switch" type="button" role="switch" aria-label="启用摄像机"
          :aria-checked="!!settings" @click="toggle">{{ settings ? '开启' : '关闭' }}<i aria-hidden="true"></i></button></footer>
      </section>
    </dialog>
  </Teleport>
</template>
<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { additionalCameraOptions, cameraFields, cameraInstruction, defaultCameraSettings, rememberedCameraSettings, type CameraSettings } from '../../../features/canvas/model/camera-settings'
import bodies from '../../../shared/assets/camera-control/bodies.webp'
import lenses from '../../../shared/assets/camera-control/lenses.webp'
import irises from '../../../shared/assets/camera-control/irises.webp'

type Field = typeof cameraFields[number]
const props = defineProps<{ settings?: CameraSettings; remembered?: unknown; anchor?: HTMLElement }>()
const emit = defineEmits<{ close: []; apply: [settings: CameraSettings, enabled: boolean] }>()
const panel = ref<HTMLDialogElement>()
const expanded = ref<keyof CameraSettings>()
const selection = computed(() => props.settings || rememberedCameraSettings(props.remembered))
const openField = computed(() => cameraFields.find(field => field.key === expanded.value))
const offsets = [-1, 0, 1] as const
const filmBodies = new Set(['Arricam LT', 'ArriFlex 435', 'IMAX Keighley', 'IMAX Film Camera'])
const sheets = {
  body: { url: bodies, columns: 3, rows: 3 }, lens: { url: lenses, columns: 5, rows: 2 },
  aperture: { url: irises, columns: 3, rows: 1 },
} as const

function displayValue(value: string) {
  return value.replace(' mm', 'mm').replace(/^f\//, 'ƒ/').replace('ZEISS', 'Zeiss')
}
function sprite(field: Field, value: string) {
  if (field.key === 'focal') return
  const index = (field.options as readonly string[]).indexOf(value)
  if (index < 0) return
  const { url, columns, rows } = sheets[field.key]
  const x = index % columns / (columns - 1) * 100
  const y = rows > 1 ? Math.floor(index / columns) / (rows - 1) * 100 : 0
  return { backgroundImage: 'url(' + url + ')', backgroundSize: columns * 100 + '% ' + rows * 100 + '%', backgroundPosition: x + '% ' + y + '%' }
}
function valueAt(field: Field, offset: number) {
  const current = selection.value[field.key]
  if (!offset) return current
  const options: readonly string[] = field.options
  const index = options.indexOf(current)
  return options[index < 0 && offset < 0 ? options.length - 1 : index + offset] || ''
}
function openChoices(key: keyof CameraSettings) {
  expanded.value = expanded.value === key ? undefined : key
}
function choose(key: keyof CameraSettings, value: string) {
  const next = { ...selection.value, [key]: value }
  emit('apply', next, Boolean(cameraInstruction(next)))
  expanded.value = undefined
}
function step(field: Field, direction: number) {
  const fallback = direction > 0 ? field.options[0] : field.options[field.options.length - 1]!
  choose(field.key, valueAt(field, direction) || fallback)
}
let lastScroll = 0
function scrollReel(field: Field, event: WheelEvent) {
  const now = performance.now()
  if (!event.deltaY || now - lastScroll < 160) return
  lastScroll = now
  step(field, Math.sign(event.deltaY))
}
function toggle() {
  emit('apply', cameraInstruction(selection.value) ? selection.value : defaultCameraSettings, !props.settings)
  expanded.value = undefined
}

function positionPanel() {
  const el = panel.value
  if (!el || !props.anchor) return
  const button = props.anchor.getBoundingClientRect()
  const left = button.left + button.width / 2 - el.offsetWidth / 2
  const top = button.top - el.offsetHeight - 8
  el.style.left = Math.max(8, Math.min(left, innerWidth - el.offsetWidth - 8)) + 'px'
  el.style.top = Math.max(8, Math.min(top >= 8 ? top : button.bottom + 8, innerHeight - el.offsetHeight - 8)) + 'px'
}
let observer: ResizeObserver | undefined
onMounted(() => {
  panel.value?.showModal()
  positionPanel()
  observer = new ResizeObserver(positionPanel)
  if (panel.value) observer.observe(panel.value)
  window.addEventListener('resize', positionPanel)
})
onBeforeUnmount(() => { observer?.disconnect(); window.removeEventListener('resize', positionPanel) })
</script>
<style scoped>
.camera-panel { position:fixed; inset:auto; margin:0; box-sizing:border-box; width:min(640px,calc(100vw - 16px)); max-width:none; max-height:calc(100dvh - 16px); overflow:auto; padding:3px; border:1px solid #353535; border-radius:18px; background:#191919; color:#f3f3f3; font:14px/1.35 system-ui,sans-serif; box-shadow:0 10px 32px #0007; }
.camera-panel::backdrop { background:#10101020; }
section { border:1px solid #343434; border-radius:15px; background:#202020; }
button { background:none; border:0; padding:0; color:inherit; font:inherit; cursor:pointer; }
button:focus-visible { outline:2px solid #ebebeb; outline-offset:-2px; }
header { display:flex; align-items:center; justify-content:space-between; padding:16px 17px 9px; }
h2 { margin:0; font-size:16px; }
.save { padding:4px 14px; border-radius:12px; color:#c6c6c6; background:#2b2b2b; font-weight:600; }
.save:hover,.choices button:hover { background:#3a3a3a; color:white; }
.columns { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); }
.column { min-width:0; text-align:center; }
.reel { position:relative; height:172px; }
.column+.column .reel::before { content:''; position:absolute; left:0; height:48%; top:26%; width:1px; background:#373737; }
.track { position:absolute; inset:0 15%; overflow:hidden; display:flex; flex-direction:column; justify-content:center; align-items:stretch; }
.frame { flex:none; height:90px; position:relative; display:grid; place-items:center; isolation:isolate; }
.frame:not(.current) { transform:scale(.72); opacity:.42; }
.frame:disabled { visibility:hidden; }
.current::before { content:''; position:absolute; z-index:-1; inset:0; background:radial-gradient(circle,#494949 0 .7px,transparent 1.2px) center / 3px 3px; mask-image:radial-gradient(ellipse closest-side,#000,transparent); }
.equipment { display:block; width:min(72%,72px); aspect-ratio:1; background-repeat:no-repeat; }
.frame strong { font-size:clamp(14px,2.5vw,22px); overflow-wrap:anywhere; }
.stock { position:absolute; bottom:0; background:#272727; padding:1px 6px; font-size:9px; color:#9c9c9c; font-weight:650; }
.arrow { position:absolute; top:50%; transform:translateY(-50%); width:19%; height:40px; display:grid; place-items:center; color:#929292; }
.prev { left:0; } .next { right:0; }
.arrow::before { content:''; border-block:5px solid transparent; }
.prev::before { border-left:8px solid currentColor; }
.next::before { border-right:8px solid currentColor; }
.arrow:hover { color:#fff; }
.caption { display:block; padding:9px 3px 0; font-weight:620; font-size:clamp(11px,2vw,14px); overflow-wrap:anywhere; }
.choices { display:flex; flex-wrap:wrap; justify-content:center; gap:5px; padding:12px 12px 0; }
.choices button { border:1px solid #444; border-radius:6px; padding:4px 8px; font-size:12px; }
.choices button[aria-pressed=true] { border-color:#c2c2c2; }
footer { display:flex; justify-content:flex-end; padding:8px 14px 9px; }
.switch { display:flex; align-items:center; gap:6px; font-size:11px; color:#c0c0c0; }
.switch i { box-sizing:border-box; padding:3px; width:28px; height:16px; background:#565656; border-radius:12px; }
.switch i::after { content:''; display:block; width:10px; height:10px; border-radius:50%; background:white; }
.switch[aria-checked=true] i { background:#dedede; } .switch[aria-checked=true] i::after { transform:translateX(12px); background:#242424; }
@media(max-width:480px) { header { padding:12px 12px 6px; } .reel { height:120px; } .frame { height:65px; } .track { inset-inline:12%; } .equipment { width:80%; } .stock { font-size:8px; } .caption { padding-top:5px; } }
@media(max-height:430px) { .reel { height:94px; } }
</style>
