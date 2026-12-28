import { modelDisplayText } from '@hidata/frontend-sdk/model-display'
import { paymentsEnabled } from '@hidata/frontend-sdk/environment'
import { ElMessageBox } from 'element-plus'

// Shared by the Home recharge entry and Canvas purchase/low-balance actions.
export const CREDIT_RECHARGE_ROUTE = paymentsEnabled ? '/payment?tab=recharge' : '/payment?tab=consumption'
export const CREDIT_ACTION_LABEL = paymentsEnabled ? '订购积分' : '积分明细'

export const isInsufficientCreditMessage = (message: string) => {
  // Provider wallets and frozen-point accounting are not user top-up problems.
  if (/供应商|服务商|渠道|冻结积分|provider|upstream/i.test(message)) return false
  return /(?:可用)?积分(?:余额)?不足/.test(message)
}

let rechargeNoticeOpen = false

export const showInsufficientCreditNotice = (
  message: string,
  openRecharge: () => void
) => {
  if (!paymentsEnabled || !isInsufficientCreditMessage(message)) return false
  if (rechargeNoticeOpen) return true
  rechargeNoticeOpen = true
  void ElMessageBox.confirm(modelDisplayText(message), '积分不足', {
    type: 'warning',
    confirmButtonText: '去充值',
    cancelButtonText: '暂不充值',
    closeOnClickModal: false
  }).then(openRecharge).catch(() => {
    // Dismissing the notice keeps the user's current draft and workspace intact.
  }).finally(() => { rechargeNoticeOpen = false })
  return true
}
