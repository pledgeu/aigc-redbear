import { ref } from 'vue'

export type WorkspaceTheme = 'dark' | 'light'
const key = 'hidataai.workspace.theme'
const legacyKey = 'hidataai.creator-home.theme'
const cookieKey = 'hidataai_workspace_theme'

function readTheme(): WorkspaceTheme {
  const query = new URLSearchParams(window.location.search).get('theme')
  if (query === 'dark' || query === 'light') return query
  const cookie = document.cookie.split('; ').find(item => item.startsWith(`${cookieKey}=`))?.split('=')[1]
  if (cookie === 'dark' || cookie === 'light') return cookie
  try { return localStorage.getItem(key) === 'light' || localStorage.getItem(legacyKey) === 'light' ? 'light' : 'dark' }
  catch { return 'dark' }
}

export const workspaceTheme = ref<WorkspaceTheme>(readTheme())

export function setWorkspaceTheme(theme: WorkspaceTheme) {
  workspaceTheme.value = theme
  document.documentElement.dataset.workspaceTheme = theme
  document.documentElement.dataset.creatorTheme = theme
  document.documentElement.style.colorScheme = theme
  document.cookie = `${cookieKey}=${theme}; Path=/; SameSite=Lax; Max-Age=31536000`
  try { localStorage.setItem(key, theme); localStorage.setItem(legacyKey, theme) } catch { /* Cookie still carries theme. */ }
  window.dispatchEvent(new CustomEvent('hidata:theme-change', { detail: theme }))
}

export function toggleWorkspaceTheme() { setWorkspaceTheme(workspaceTheme.value === 'dark' ? 'light' : 'dark') }

setWorkspaceTheme(workspaceTheme.value)
window.addEventListener('storage', event => {
  if (event.key === key || event.key === legacyKey) setWorkspaceTheme(event.newValue === 'light' ? 'light' : 'dark')
})
window.addEventListener('hidata:theme-change', event => {
  const next = (event as CustomEvent<WorkspaceTheme>).detail
  if ((next === 'light' || next === 'dark') && next !== workspaceTheme.value) setWorkspaceTheme(next)
})
