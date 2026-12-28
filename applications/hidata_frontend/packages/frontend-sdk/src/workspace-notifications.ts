export type WorkspaceNotice = {
  id: string
  title: string
  description: string
  actionLabel?: string
}

export type NoticeUser = { id: number; needs_credentials?: boolean }
export type NoticeStorage = Pick<Storage, 'getItem' | 'setItem'>

export function accountNotices(user: NoticeUser | null): WorkspaceNotice[] {
  if (!user?.needs_credentials) return []
  return [{
    id: 'account-credentials-v1',
    title: '设置账号和密码',
    description: '你已通过手机号登录。设置账号和密码后，下次可使用账号或手机号搭配密码登录。',
    actionLabel: '前往设置',
  }]
}

export const noticeStorageKey = (userId: number) => `hidataai.notifications.read.v1:${userId}`

export function readNoticeIds(storage: NoticeStorage, userId: number): string[] {
  try {
    const value: unknown = JSON.parse(storage.getItem(noticeStorageKey(userId)) || '[]')
    return Array.isArray(value) ? value.filter((id): id is string => typeof id === 'string').slice(-100) : []
  } catch {
    return []
  }
}

export function markNoticesRead(storage: NoticeStorage, userId: number, ids: string[], previous: string[] = []): string[] {
  const next = [...new Set([...readNoticeIds(storage, userId), ...previous, ...ids])].slice(-100)
  try { storage.setItem(noticeStorageKey(userId), JSON.stringify(next)) } catch { /* Keep read state for this mounted session. */ }
  return next
}
