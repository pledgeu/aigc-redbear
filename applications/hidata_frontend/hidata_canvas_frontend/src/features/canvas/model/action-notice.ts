const CAPACITY_MESSAGE = '当前算力紧张，请稍后重试。'

export const referenceUploadNotice = (status: unknown) => {
  if (status === 409) return '原上传记录与当前素材不一致，请重新选择文件后上传。'
  if (status === 415) return '参考素材格式不受支持或与扩展名不符，请按真实格式重新导出或更换文件后上传。'
  if (status === 413) return '参考素材超过上传大小限制，请压缩或更换文件后上传。'
  return ''
}
export const referenceUploadRetryNotice = '参考素材暂未上传成功，将自动重试，请保留本机草稿。'

// Only these product messages may bypass redaction on a failed node.
const INPUT_MESSAGES = new Set([
  referenceUploadNotice(409),
  referenceUploadNotice(413),
  referenceUploadNotice(415),
  referenceUploadRetryNotice,
  '请等待参考图上传或生成完成，或断开未就绪的参考图连线',
  '参考素材上传等待超时，请检查网络后重试',
  '已连接参考图，请选择参考模式或断开图片连线。',
  '请检查首帧和尾帧图片是否已上传。',
  '参考图未通过内容审核，请更换参考图后重新生成。',
  '参考图宽高比需在 0.4 至 2.5 之间，请补边或更换图片。',
  '本次请求未获受理，请检查参考素材、提示词和生成参数。',
  '当前视频线路暂不可用，请切换模型或稍后再试。',
  '所选生成模式与参考素材角色不一致',
  '参考音频必须同时提供图片或视频',
  '参考音视频缺少时长，请重新上传素材',
  '已选渠道不支持当前比例、时长、清晰度或素材组合，请调整参数',
  '任务未提交成功，未扣除生成积分。请确认模型和参数后重新生成。'
])

function materialNotice(value: string): string {
  const text = value.replace(/^(?:提交失败|执行失败|素材错误)[:：] */u, '')
  return INPUT_MESSAGES.has(text) || /^参考(?:音频|视频)总?时长超过[0-9]{1,4}(?:[.][0-9]{1,3})?秒，请裁剪后重试。$/u.test(text)
    ? text : ''
}

export function publicGenerationError(value: unknown): string {
  const message = String(value || '').trim()
  return message ? materialNotice(message) || CAPACITY_MESSAGE : ''
}

// Also cover old saved node errors and older servers during rolling upgrades.
export function publicActionMessage(value: unknown): string {
  const message = String(value || '').trim()
  const notice = materialNotice(message)
  if (notice) return notice
  if (/失败|异常|错误|\b(?:failed|error|http\s*[45]\d\d)\b|供应商|服务商|fullcup|jinchuan|rayix|raysix|wavespeed|xiaojuzi|小橘子|api易|火山方舟|火山引擎|azure|openai|oasis|tencent|token6688/i.test(message)) {
    return CAPACITY_MESSAGE
  }
  if (/算力紧张|provider_account_overdue|rayix_model_package_inactive|rayix_upstream_auth_unavailable|accountoverdueerror|insufficient[_ ](?:balance|quota)|exceeded_current_quota_error/i.test(message)
    || /(?:供应商|服务商|rayix|raysix).*(?:余额不足|欠费|未订购|资费包.*到期)/i.test(message)) {
    return CAPACITY_MESSAGE
  }
  return message
}

export function actionNoticeType(message: string): 'info' | 'warning' | 'error' {
  if (/算力紧张|稍后|繁忙|排队|处理中|正在|等待|暂不可用|暂时不可用/.test(message)) return 'info'
  if (/请先|请选择|请输入|请上传|请添加|至少|最多|不支持|不足|超出|超过|未能|超时|网络|无法|取消|权限|下载/.test(message)) return 'warning'
  return 'error'
}

export function downloadFailureMessage(error: unknown): string {
  const name = (error as { name?: string })?.name
  const raw = String((error as { message?: string })?.message || '')
  if (name === 'NotAllowedError' || name === 'SecurityError' || /createWritable|FileSystemFileHandle/.test(raw)) {
    return '浏览器未允许保存文件，请检查下载权限或更换保存位置后重试'
  }
  if (name === 'QuotaExceededError') return '保存空间不足，请清理磁盘或更换保存位置后重试'
  if (/登录/.test(raw)) return '请先登录后再下载该文件'
  if (/超时/.test(raw)) return '下载响应超时，请稍后重试'
  return '下载暂未完成，请检查网络后重试'
}
