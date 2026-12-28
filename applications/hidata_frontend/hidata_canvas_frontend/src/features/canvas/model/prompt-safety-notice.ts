import { ElMessageBox } from 'element-plus'

const sensitivePromptMessage = '提示词包含敏感内容，请修改后重试'
let noticeOpen = false

export const isSensitivePromptMessage = (message: string) => message.includes(sensitivePromptMessage)

export const showSensitivePromptNotice = (message: string): boolean => {
  if (!isSensitivePromptMessage(message)) return false
  if (!noticeOpen) {
    noticeOpen = true
    void ElMessageBox.alert(sensitivePromptMessage, '提示词敏感', {
      type: 'warning',
      confirmButtonText: '返回修改',
      closeOnClickModal: false,
      closeOnPressEscape: true
    }).catch(() => undefined).finally(() => { noticeOpen = false })
  }
  return true
}
