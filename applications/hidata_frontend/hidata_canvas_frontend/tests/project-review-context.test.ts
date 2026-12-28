import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'

// Project-review rules shared by services/auth and services/projectReview.
// They live in a dependency-free module so auth does not import projectReview.
const hooks = registerSourceHooks()
test.after(() => hooks.deregister())

const setSearch = (search: string) => {
  ;(globalThis as any).window = { location: { search } }
}

const context = await import('../src/shared/api/project-review-context.ts')

test('only the project_viewer role is a project viewer', () => {
  assert.equal(context.isProjectViewerUser({ role: 'project_viewer' }), true)
  assert.equal(context.isProjectViewerUser({ role: 'admin' }), false)
  assert.equal(context.isProjectViewerUser({}), false)
  assert.equal(context.isProjectViewerUser(null), false)
  assert.equal(context.isProjectViewerUser(undefined), false)
})

test('review user comes from the review_user query parameter', () => {
  setSearch('?review_user=42&x=1')
  assert.equal(context.reviewUserId(), '42')
  setSearch('')
  assert.equal(context.reviewUserId(), '')
})

test('review header is limited to project read endpoints', () => {
  for (const path of [
    '/api/canvas/workflows/1',
    '/api/upload/file', '/api/generate/history', '/api/generate/tasks/9'
  ]) assert.equal(context.reviewReadPath(path), true, path)
  for (const path of ['/api/auth/me', '/api/payment/orders', '/api/unknown/projects', '/api/generate/run', '/x/api/canvas/workflows']) {
    assert.equal(context.reviewReadPath(path), false, path)
  }
})

test('projectReview keeps re-exporting the request helpers', async () => {
  const source = await import('node:fs').then(fs => fs.readFileSync(new URL('../src/shared/api/project-review.ts', import.meta.url), 'utf8'))
  assert.match(source, /export \{ reviewReadPath, reviewUserId \} from '\.\/project-review-context'/)
  const auth = await import('node:fs').then(fs => fs.readFileSync(new URL('../src/shared/api/auth.ts', import.meta.url), 'utf8'))
  assert.doesNotMatch(auth, /from '\.\/projectReview'/, 'auth must not import projectReview (import cycle)')
})
