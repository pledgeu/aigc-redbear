"""Bounded APIyi diagnostics: never log prompts, images, URLs or raw bodies."""
import logging
import re
from applications.hidata_aiend.src.utils.exception import BusinessException

logger = logging.getLogger(__name__)
POLICY_REASONS = {'SAFETY', 'IMAGE_SAFETY', 'PROHIBITED_CONTENT', 'BLOCKLIST', 'SPII'}

def token(value):
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', value) else ''

def failure(response, payload, *, fallback='PROVIDER_INVALID_RESPONSE', timings=None):
    body = payload if isinstance(payload, dict) else {}
    feedback = body.get('promptFeedback') or body.get('prompt_feedback') or {}
    feedback = feedback if isinstance(feedback, dict) else {}
    block = token(feedback.get('blockReason') or feedback.get('block_reason'))
    if block == 'BLOCK_REASON_UNSPECIFIED':
        block = ''
    candidates = body.get('candidates')
    candidates = candidates if isinstance(candidates, list) else []
    reasons = [token(c.get('finishReason') or c.get('finish_reason')) for c in candidates if isinstance(c, dict)]
    error = body.get('error')
    error = error if isinstance(error, dict) else {}
    upstream_code = token(error.get('code')) or token(error.get('status')) or token(error.get('type'))
    # Provider messages may echo private input. Inspect for classification only.
    message = str(error.get('message') or '')[:4000].lower()
    policy = upstream_code.lower() in {'content_policy_violation', 'safety', 'image_safety', 'content_filter'} or any(
        word in message for word in ('content_policy_violation', 'safety filter', 'safety policy', 'content policy', '内容审核', '敏感内容'))
    if block in POLICY_REASONS:
        code, text = 'INPUT_CONTENT_POLICY_VIOLATION', 'API易在输入审核阶段拦截了提示词或参考图；供应商未区分具体是哪一项'
    elif any(reason in POLICY_REASONS for reason in reasons):
        code, text = 'OUTPUT_CONTENT_POLICY_VIOLATION', 'API易在生成结果审核阶段拦截了图片'
    elif policy:
        code, text = 'CONTENT_POLICY_VIOLATION', 'API易内容审核未通过；供应商未明确区分提示词、参考图或生成结果'
    elif block:
        code, text = 'PROVIDER_CONTENT_BLOCKED', 'API易明确拦截了本次输入，但未提供具体审核原因'
    elif 'RECITATION' in reasons or 'IMAGE_RECITATION' in reasons:
        code, text = 'OUTPUT_COPYRIGHT_RESTRICTION', 'API易生成结果触发版权限制'
    elif fallback == 'PROVIDER_NO_IMAGE':
        code, text = fallback, 'API易已返回响应但没有图片；未提供明确的内容审核原因'
    elif response.status_code != 200 or error:
        code, text = 'PROVIDER_HTTP_ERROR', 'API易返回错误响应'
        if response.status_code in {401,403}: text += '，请检查服务商权限'
        elif response.status_code == 429: text += '，服务商限流或额度不足'
        elif response.status_code == 402: text += '，服务商额度不足'
    else:
        code, text = fallback, 'API易响应格式或图片数据无效，无法确认生成结果，已停止自动重复提交'
    details = {'provider': 'apiyi', 'error_code': code, 'status_code': response.status_code,
               'provider_request_id': token(response.headers.get('x-request-id')) or token(body.get('responseId')),
               'provider_error_code': upstream_code, 'block_reason': block,
               'finish_reasons': [r for r in reasons[:8] if r], 'timings': timings or {}}
    # A valid synchronous refusal/empty result is terminal, not an unknown POST.
    definitive = code not in {'PROVIDER_INVALID_RESPONSE', 'PROVIDER_HTTP_ERROR'}
    status = 422 if definitive else (response.status_code if response.status_code in {400,401,402,403,404,422,429} else 424)
    logger.warning('APIYI image failure details=%s', details)
    return BusinessException(f'{text}（错误码：{code}）', status,
                             submission_rejected=response.status_code in {400,401,402,403,404,422,429},
                             provider_error=details)


def has_image_data(payload, gpt=False):
    if not isinstance(payload, dict): return False
    if gpt:
        return any(isinstance(item, dict) and item.get('b64_json') for item in payload.get('data', []) or [])
    return any(isinstance(part, dict) and (part.get('inlineData') or part.get('inline_data')) and not part.get('thought')
               for c in payload.get('candidates', []) or [] if isinstance(c, dict)
               for part in (c.get('content') or {}).get('parts', []) or [])
