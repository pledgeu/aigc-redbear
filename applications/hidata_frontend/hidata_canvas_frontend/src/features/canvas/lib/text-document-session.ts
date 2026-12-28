/** Keep local edits separate from asynchronous generation/synchronization. */
export const reconcileTextDraft = (base: string, draft: string, incoming: string) => {
  if (draft === base || draft === incoming) return { base: incoming, draft: incoming, conflict: false }
  return { base, draft, conflict: incoming !== base }
}

export const canSaveTextDraft = (base: string, incoming: string, readonly: boolean, busy: boolean) => (
  !readonly && !busy && base === incoming
)

export const textDocumentFilename = (title: string, extension: 'md' | 'txt') => (
  `${title.replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_').trim() || '文本'}.${extension}`
)
