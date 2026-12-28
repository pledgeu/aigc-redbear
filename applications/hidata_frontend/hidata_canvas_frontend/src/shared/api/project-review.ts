import { getCachedUser } from './auth'
import { isProjectViewerUser, reviewUserId } from './project-review-context'

export { reviewReadPath, reviewUserId } from './project-review-context'

export const isProjectViewer = () => isProjectViewerUser(getCachedUser())
export const isProjectReadOnly = () => isProjectViewer() && Boolean(reviewUserId())

/** Lock editable DOM controls, including controls mounted in Vue Teleports.
 * View actions are retained; explicit mutation controls carry data-review-write.
 * Backend authorization remains authoritative even without this presentation layer.
 */
export function installProjectReviewControls() {
  const lock = () => {
    document.body.classList.toggle('project-review-mode', isProjectReadOnly())
    if (!isProjectReadOnly()) return
    document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('input:not([data-review-browse]), textarea').forEach(el => {
      if (el instanceof HTMLInputElement && ['checkbox', 'radio', 'file', 'range', 'color'].includes(el.type)) el.disabled = true
      else el.readOnly = true
    })
    document.querySelectorAll<HTMLSelectElement>('select').forEach(el => { el.disabled = true })
    document.querySelectorAll<HTMLElement>('[contenteditable="true"]').forEach(el => el.setAttribute('contenteditable', 'false'))
    document.querySelectorAll<HTMLElement>('[data-review-write], button[type="submit"]').forEach(el => {
      if (el instanceof HTMLButtonElement) el.disabled = true
      if (el.getAttribute('aria-disabled') !== 'true') el.setAttribute('aria-disabled', 'true')
      if (el.title !== '只读查看，不可修改') el.title = '只读查看，不可修改'
    })
  }
  const block = (event: Event) => {
    if (!isProjectReadOnly() || !(event.target instanceof Element)) return
    if (event.target.closest('[data-review-browse]')) return
    if (event.target.closest('[data-review-write], button[type="submit"]') || ['beforeinput', 'drop', 'paste', 'submit'].includes(event.type)) {
      event.preventDefault(); event.stopImmediatePropagation()
    }
  }
  const events = ['click', 'dblclick', 'pointerdown', 'beforeinput', 'drop', 'paste', 'submit']
  events.forEach(name => document.addEventListener(name, block, true))
  const observer = new MutationObserver(lock)
  observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['contenteditable'] })
  lock()
  return () => { observer.disconnect(); events.forEach(name => document.removeEventListener(name, block, true)) }
}
