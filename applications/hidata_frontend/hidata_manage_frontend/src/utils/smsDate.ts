/** Accept older hour-only API timestamps during rolling deployments. */
export function formatSmsDate(value: string | null | undefined, includeTime = false): string {
  if (!value) return '—'
  const normalized = value.replace(/T(\d{2})(Z|[+-]\d{2}:\d{2})$/, 'T$1:00:00$2')
  const date = new Date(normalized)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    ...(includeTime ? {
      hour: '2-digit' as const, minute: '2-digit' as const, second: '2-digit' as const, hour12: false,
    } : {}),
  }).format(date)
}
