import assert from 'node:assert/strict'
import test from 'node:test'
import { pathToFileURL } from 'node:url'

const { publicActionMessage, publicGenerationError } = await import(process.env.CANVAS_RECOVERY_SOURCE
  ? pathToFileURL(process.env.CANVAS_RECOVERY_SOURCE + '/canvas/model/actionNotice.ts').href
  : '../src/features/canvas/model/action-notice.ts')

test('Canvas notices hide provider diagnostics from current and historical tasks', () => {
  for (const message of [
    '执行失败: FullCup 提交响应异常（HTTP 500）；无法确认供应商是否受理，未自动重复提交。本次任务已结束，平台已停止自动重复提交，请联系支持核对。',
    '此前 rayix：当前供应商模型不可用。小橘子提交失败',
    'WaveSpeed generation failed: https://private.invalid/task',
    '执行失败：NewPrivateSupplier connection error',
  ]) assert.equal(publicActionMessage(message), '当前算力紧张，请稍后重试。')
  assert.equal(publicActionMessage('请选择参考图片'), '请选择参考图片')
})

test('only safe material feedback survives node storage and the toast prefix', () => {
  for (const msg of [
    '参考音频总时长超过15秒，请裁剪后重试。',
    '参考视频时长超过30秒，请裁剪后重试。',
    '请检查首帧和尾帧图片是否已上传。',
    '参考图未通过内容审核，请更换参考图后重新生成。',
    '参考图宽高比需在 0.4 至 2.5 之间，请补边或更换图片。',
    '当前视频线路暂不可用，请切换模型或稍后再试。',
    '本次请求未获受理，请检查参考素材、提示词和生成参数。'
  ]) {
    assert.equal(publicGenerationError(msg), msg)
    assert.equal(publicActionMessage('提交失败: ' + msg), msg)
    assert.equal(publicActionMessage('执行失败: ' + msg), msg)
    assert.equal(publicGenerationError(msg + ' https://private.invalid'), '当前算力紧张，请稍后重试。')
    assert.equal(publicActionMessage('执行失败: ' + msg + ' https://private.invalid'), '当前算力紧张，请稍后重试。')
  }
})
