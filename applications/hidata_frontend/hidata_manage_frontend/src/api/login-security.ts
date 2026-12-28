import { adminFetch } from '../services/adminAuth'
import { unwrap } from './admin'

export async function unlockUserLogin(userId: number): Promise<{ id: number }> {
  return unwrap(await adminFetch(`/api/admin/users/${userId}/unlock-login`, { method: 'POST' }), '解锁失败')
}
