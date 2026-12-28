import * as THREE from 'three'
import { validateCompiledScene } from './scene3d-program-guard.ts'

let sourcePromise: Promise<string> | undefined
const builderSource = () => sourcePromise ||= fetch(import.meta.env.BASE_URL + 'scene3d-builder.js', { credentials: 'omit', cache: 'no-store' }).then(async response => {
  if (!response.ok) throw new Error('3D建模运行环境加载失败，请刷新重试')
  return response.text()
}).catch(error => { sourcePromise = undefined; throw error })

/** Generated code never runs in the application's origin or DOM. */
export const compileScene3DProgram = async (code: string, signal: AbortSignal): Promise<THREE.Group> => {
  const source = await builderSource()
  if (signal.aborted) throw new DOMException('Cancelled', 'AbortError')
  const json = await new Promise<any>((resolve, reject) => {
    const frame = document.createElement('iframe'), id = crypto.randomUUID()
    frame.sandbox.add('allow-scripts'); frame.hidden = true; frame.setAttribute('aria-hidden', 'true')
    frame.referrerPolicy = 'no-referrer'
    frame.src = import.meta.env.BASE_URL + 'scene3d-sandbox.html'
    const finish = (error?: Error, result?: unknown) => {
      clearTimeout(timer); window.removeEventListener('message', receive); signal.removeEventListener('abort', abort); frame.remove()
      if (error) reject(error); else resolve(result)
    }
    const abort = () => finish(new DOMException('Cancelled', 'AbortError'))
    const receive = (event: MessageEvent) => {
      if (event.source !== frame.contentWindow || event.data?.type !== 'hidata-scene3d-built' || event.data.id !== id) return
      const payload = event.data.payload
      if (!payload?.ok) { finish(new Error(String(payload?.error || '建模程序未返回场景').slice(0, 1000))); return }
      try { validateCompiledScene(payload.result); finish(undefined, payload.result) } catch (error) { finish(error as Error) }
    }
    const timer = window.setTimeout(() => finish(new Error('建模程序执行超过12秒，请减少循环或几何细分后重试')), 12000)
    window.addEventListener('message', receive); signal.addEventListener('abort', abort, { once: true })
    frame.onload = () => frame.contentWindow?.postMessage({ type: 'build', id, source, code }, '*')
    document.body.appendChild(frame)
  })
  const root = new THREE.ObjectLoader().parse(json)
  if (!(root instanceof THREE.Group)) throw new Error('模型返回类型无效')
  return root
}
