// Project-review request context with no dependency on the auth service.
// `auth.ts` needs these rules to tag read requests, while `projectReview.ts`
// needs the cached user from `auth.ts`; keeping the shared rules here breaks
// the auth <-> projectReview import cycle without changing either API.

export const PROJECT_VIEWER_ROLE = 'project_viewer'

export const isProjectViewerUser = (user: { role?: unknown } | null | undefined) => (
  user?.role === PROJECT_VIEWER_ROLE
)

export const reviewUserId = () => new URLSearchParams(window.location.search).get('review_user') || ''

export const reviewReadPath = (path: string) => /^\/api\/(canvas\/workflows|upload\/|generate\/(history|tasks))/.test(path)
