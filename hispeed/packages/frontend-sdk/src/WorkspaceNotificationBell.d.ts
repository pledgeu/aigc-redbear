import type { DefineComponent } from 'vue'
import type { WorkspaceNotice } from './workspace-notifications'
declare const WorkspaceNotificationBell: DefineComponent<{
  userId: number
  notices: WorkspaceNotice[]
  theme?: string
  onAction?: (notice: WorkspaceNotice) => void
}>
export default WorkspaceNotificationBell
