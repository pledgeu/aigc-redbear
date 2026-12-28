import type { DefineComponent } from 'vue'

declare const UnifiedWorkspaceNav: DefineComponent<{ themeSwitchEnabled?: boolean; initialUser?: { id: number; account?: string; username?: string; needs_credentials?: boolean } }>
export default UnifiedWorkspaceNav
