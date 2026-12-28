"""Safe fixed provider diagnostics; never persist an arbitrary upstream message."""
import re

APIYI_TERMINAL_CODES = frozenset({
    'INPUT_CONTENT_POLICY_VIOLATION', 'OUTPUT_CONTENT_POLICY_VIOLATION',
    'CONTENT_POLICY_VIOLATION', 'OUTPUT_COPYRIGHT_RESTRICTION',
    'PROVIDER_CONTENT_BLOCKED', 'PROVIDER_NO_IMAGE',
})

def apiyi_terminal_failure(message):
    text = str(message or '')
    match = re.search(r'错误码：[ ]*([A-Z_]+)', text)
    return text.startswith('API易') and bool(match and match[1] in APIYI_TERMINAL_CODES)


def submission_failure_reason(cause):
    """Retain a known transport class without claiming a moderation outcome."""
    message = str(getattr(cause, 'message', '') or '')
    for marker, reason in (
        ('RayiX返回无效响应', 'RayiX返回了无法解析的响应'),
        ('RayiX任务提交响应超时', 'RayiX任务提交响应超时'),
        ('无法连接RayiX服务', 'RayiX连接异常'),
    ):
        if message.startswith(marker):
            return reason + '；无法确认供应商是否受理，未自动重复提交。'
    if message.startswith('FullCup') and any(marker in message for marker in (
        '提交结果不确定', '返回无效响应', '未返回任务 ID',
    )):
        status = re.search(r'\bHTTP ([1-5][0-9]{2})\b', message)
        detail = f'（HTTP {status[1]}）' if status else ''
        return f'FullCup 提交响应异常{detail}；无法确认供应商是否受理，未自动重复提交。'
    for marker, safe in (
        ('API易等待响应超时', 'API易等待响应超时；未收到可确认的生成结果。'),
        ('API易上传请求超时', 'API易上传请求超时；无法确认供应商是否受理。'),
        ('API易图片传输异常或超时', 'API易图片传输异常或超时；无法确认供应商是否受理。'),
        ('API易响应格式或图片数据无效', 'API易响应格式或图片数据无效；无法确认生成结果。'),
        ('API易未返回有效图片', 'API易没有返回可解析的图片；旧版未记录更具体原因。'),
        ('API易返回错误响应', 'API易返回上游错误响应；无法确认生成结果。'),
    ):
        if message.startswith(marker): return safe
    return {
        'AIEND_READ_TIMEOUT': '平台等待AIEND响应超时；无法确认供应商是否完成。',
        'AIEND_INVALID_RESPONSE': 'AIEND返回非JSON响应；无法确认供应商是否完成。',
        'AIEND_CONNECTION_ERROR': '平台与AIEND连接中断；无法确认供应商是否受理。',
    }.get(str(getattr(cause, 'error_code', '')), '')

_REASON_LABELS = {
    'PROVIDER_MODEL_UNAVAILABLE': '当前供应商模型或接口不可用，请联系管理员核查渠道状态',
    'PROVIDER_BUSY': '供应商生成服务繁忙，请稍后再试',
    'INPUT_CONTENT_POLICY_VIOLATION': '提示词或参考素材被输入审核拦截',
    'OUTPUT_CONTENT_POLICY_VIOLATION': '生成结果被输出审核拦截',
    'CONTENT_POLICY_VIOLATION': '内容审核未通过，供应商未区分提示词或参考图',
    'OUTPUT_COPYRIGHT_RESTRICTION': '生成结果触发版权限制',
    'PROVIDER_CONTENT_BLOCKED': '输入被拦截，供应商未提供具体原因',
    'PROVIDER_NO_IMAGE': '已返回响应但没有图片，未说明审核原因',
    'INPUT_PRIVACY_POLICY_VIOLATION': '参考素材被供应商输入审核拦截，请使用符合要求且已授权的素材',
    'INPUT_VIDEO_NOT_SUPPORTED': '当前渠道不支持视频参考，请移除视频参考或手动换模型',
    'INPUT_IMAGE_RESOLUTION_TOO_SMALL': '参考图片尺寸低于该渠道要求，请调整图片尺寸',
    'PROVIDER_BALANCE_INSUFFICIENT': '供应商余额或额度不足，请联系管理员处理',
}

def route_failure_evidence(provider, exc):
    from applications.hidata_backend.hidata_common_backend.src.utils.generation_error import normalize_generation_error
    normalized = normalize_generation_error(exc.error_code, exc.message, getattr(exc, 'raw_error', None))
    status = getattr(exc, 'status_code', 502)
    status = status if isinstance(status, int) and 100 <= status <= 599 else 502
    code = normalized.code if re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', normalized.code) else 'PROVIDER_ERROR'
    return {'provider_code': provider, 'error_code': code, 'status_code': status,
            'message': _REASON_LABELS.get(code, f'供应商返回 HTTP {status}')}


def prior_failure_summary(history):
    if not isinstance(history, list): return ''
    summaries = []
    for entry in history[-4:]:
        if not isinstance(entry, dict): continue
        provider = str(entry.get('provider_code') or '')
        reason = _REASON_LABELS.get(entry.get('error_code'))
        if re.fullmatch(r'[a-z0-9_-]{1,40}', provider) and reason:
            summaries.append(f'此前 {provider}：{reason}。')
    return ''.join(summaries)
