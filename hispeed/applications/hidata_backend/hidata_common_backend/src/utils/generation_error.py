from __future__ import annotations

import re
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class NormalizedGenerationError:
    code: str
    message: str
    category: str
    guidance: str
    provider_error_code: str
    retryable: bool | None


_PROVIDER_CODE_PATTERN = re.compile(
    r"(?:错误码|error[_\s-]*code)\s*[:：=]\s*([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)


def _provider_error_code(error_message: str) -> str:
    match = _PROVIDER_CODE_PATTERN.search(error_message)
    return match.group(1) if match else ""


def normalize_generation_error(
    error_code: str | None,
    error_message: str | None,
    raw_details: str | None = None,
) -> NormalizedGenerationError:
    """将供应商错误转换为稳定、可操作且不泄露内部细节的产品语义。"""
    raw_code = str(error_code or "").strip()
    raw_message = str(error_message or "生成任务执行失败").strip()
    try:
        details = json.loads(raw_details) if isinstance(raw_details, str) and len(raw_details) <= 8000 else {}
    except (ValueError, TypeError):
        details = {}
    if not isinstance(details, dict):
        details = {}
    provider_code = _provider_error_code(f"{raw_message} {raw_details or ''}")
    structured_code = details.get("provider_error_code")
    if not provider_code and isinstance(structured_code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", structured_code):
        provider_code = structured_code
    combined = f"{raw_code} {provider_code} {raw_message} {raw_details or ''}".lower()

    if "GENERATION_ACCESS_DENIED" in (raw_code, provider_code):
        return NormalizedGenerationError(
            code="GENERATION_ACCESS_DENIED", message="视频生成请求被拒绝。",
            category="provider_configuration", guidance="请保留任务号并联系管理员核实该功能的可用性。",
            provider_error_code="GENERATION_ACCESS_DENIED", retryable=False,
        )

    if raw_code == "PROVIDER_MODEL_UNAVAILABLE" or (
        details.get("provider_code") == "jinchuan" and details.get("phase") == "provider_submit"
        and details.get("upstream_http_status") == 404
    ):
        return NormalizedGenerationError(
            code="PROVIDER_MODEL_UNAVAILABLE", message="当前供应商模型或接口暂不可用。",
            category="provider_configuration", guidance="请联系管理员核查渠道状态，恢复前请选择其他可用模型。",
            provider_error_code=provider_code, retryable=False,
        )

    if provider_code == "UPSTREAM_BUSY" and details.get("terminal") is True:
        return NormalizedGenerationError(
            code="PROVIDER_BUSY", message="供应商生成服务繁忙，本次任务未能完成。",
            category="provider_capacity", guidance="本次积分已自动退还，请稍后再试，无需反复修改提示词。",
            provider_error_code=provider_code, retryable=False,
        )

    if provider_code == "CONTENT_REJECTED" and details.get("terminal") is True:
        return NormalizedGenerationError(
            code="CONTENT_POLICY_VIOLATION", message="本次生成被服务商内容审核拦截，积分已自动退还。",
            category="content_policy", guidance="请调整提示词或参考素材后再试，相同内容重复提交无法解决审核拒绝。",
            provider_error_code=provider_code, retryable=False,
        )

    if raw_code == "FULLCUP_SUBMISSION_UNCERTAIN" or (
        "fullcup" in combined and any(marker in combined for marker in (
            "提交结果不确定", "返回无效响应", "未返回任务 id",
        ))
    ):
        return NormalizedGenerationError(
            code="FULLCUP_SUBMISSION_UNCERTAIN",
            message="FullCup 提交响应异常，暂时无法确认供应商是否受理。",
            category="provider_submission_uncertain",
            guidance="平台已停止自动重复提交，请联系管理员核查供应商记录后再决定是否重新生成。",
            provider_error_code=provider_code, retryable=False,
        )

    upstream = raw_code.startswith("AIEND_") or raw_message.lower().startswith(("fullcup", "rayix", "api易", "oasis"))
    if raw_code == "PROVIDER_BALANCE_INSUFFICIENT" or (upstream and any(marker in combined for marker in (
        "余额不足", "insufficient balance", "insufficient_balance", "insufficient credits", "insufficient_quota",
    ))):
        return NormalizedGenerationError(
            code="PROVIDER_BALANCE_INSUFFICIENT", message="当前供应商额度不足，暂时无法生成。",
            category="provider_configuration",
            guidance="请联系管理员检查该渠道余额或额度，恢复后再试。",
            provider_error_code=provider_code, retryable=False,
        )

    if raw_code == "INPUT_VIDEO_NOT_SUPPORTED" or "当前模型不支持视频素材" in combined:
        return NormalizedGenerationError(
            code="INPUT_VIDEO_NOT_SUPPORTED", message="当前模型渠道暂不支持视频参考。",
            category="invalid_input_media", guidance="请移除视频参考，或手动选择支持视频参考的模型后再生成。",
            provider_error_code=provider_code, retryable=False,
        )

    if raw_code == "PROVIDER_ROUTES_EXHAUSTED":
        return NormalizedGenerationError(
            code=raw_code, message=raw_message, category="provider_routes_exhausted",
            guidance="请按各渠道的失败原因处理；重复点击不会解决素材或渠道限制。",
            provider_error_code=provider_code, retryable=False,
        )

    if provider_code in {"PROVIDER_NO_IMAGE", "PROVIDER_CONTENT_BLOCKED"}:
        return NormalizedGenerationError(
            code=provider_code,
            message=raw_message,
            category="provider_no_image" if provider_code == "PROVIDER_NO_IMAGE" else "content_policy",
            guidance="本次积分已自动退还。请调整提示词或参考图后重试。",
            provider_error_code=provider_code,
            retryable=False,
        )

    if "环境变量未配置" in combined or (
        "model environment variable" in combined and "not configured" in combined
    ):
        return NormalizedGenerationError(
            code="PROVIDER_MODEL_NOT_CONFIGURED",
            message="当前模型尚未完成服务配置，本次积分已自动退还。",
            category="platform_configuration",
            guidance="请联系管理员完成模型配置后再试。",
            provider_error_code=provider_code,
            retryable=False,
        )

    if "video duration" in combined and (
        "less than or equal to 15.2" in combined or "<= 15.2" in combined
    ):
        return NormalizedGenerationError(
            code="INPUT_VIDEO_DURATION_EXCEEDED",
            message="来源视频实际时长超过当前模型允许的 15.2 秒，本次积分已自动退还。",
            category="invalid_input_media",
            guidance="请将来源视频裁剪到 15.1 秒以内后重新上传。",
            provider_error_code=provider_code,
            retryable=False,
        )

    if raw_code in {"AIEND_SUBMIT_TIMEOUT", "AIEND_STAGED_ROUTE_UNAVAILABLE"}:
        return NormalizedGenerationError(
            code=raw_code,
            message="生成服务提交链路异常，本次积分已自动退还。",
            category="provider_submission_uncertain",
            guidance="请稍后重新生成；平台不会自动重复提交。",
            provider_error_code=provider_code,
            retryable=False,
        )

    if (
        "copyright restriction" in combined
        or "copyright_restriction" in combined
        or "版权限制" in combined
    ):
        return NormalizedGenerationError(
            code="OUTPUT_COPYRIGHT_RESTRICTION",
            message="生成结果可能涉及受版权保护内容，本次积分已自动退还。",
            category="output_copyright_restriction",
            guidance="请改用原创素材并减少知名角色或影视 IP 的标志性描述后重试。",
            provider_error_code=provider_code,
            retryable=False,
        )

    if (
        "outputvideosensitivecontentdetected" in combined
        or "output_content_policy_violation" in combined
        or ("output" in combined and "policyviolation" in combined)
    ):
        return NormalizedGenerationError(
            code="OUTPUT_CONTENT_POLICY_VIOLATION",
            message="生成结果在服务商输出审核阶段被拦截，本次积分已自动退还。",
            category="output_content_policy",
            guidance="请弱化高风险画面描述并使用中性动作后重试。",
            provider_error_code=provider_code,
            retryable=False,
        )

    if (
        "inputvideosensitivecontentdetected" in combined
        or "inputimagesensitivecontentdetected" in combined
        or "input_content_policy_violation" in combined
        or "input_privacy_policy_violation" in combined
        or "may contain real person" in combined
        or ("input" in combined and "policyviolation" in combined)
    ):
        privacy = (
            "privacyinformation" in combined or "may contain real person" in combined
        )
        return NormalizedGenerationError(
            code=(
                "INPUT_PRIVACY_POLICY_VIOLATION"
                if privacy
                else "INPUT_CONTENT_POLICY_VIOLATION"
            ),
            message="参考素材在服务商输入审核阶段被拦截，本次积分已自动退还。",
            category=("input_privacy_policy" if privacy else "input_content_policy"),
            guidance="请更换已授权且不含隐私或敏感内容的参考素材后重试。",
            provider_error_code=provider_code,
            retryable=False,
        )

    if any(
        marker in combined
        for marker in (
            "sensitivecontent",
            "datainspectionfailed",
            "inappropriate content",
            "content flagged",
            "potentially sensitive",
            "policyviolation",
            "content_policy",
            "moderation",
        )
    ):
        return NormalizedGenerationError(
            code="CONTENT_POLICY_VIOLATION",
            message="本次生成被服务商内容审核拦截，积分已自动退还。",
            category="content_policy",
            guidance="请调整提示词或参考素材，减少敏感内容后重试。",
            provider_error_code=provider_code,
            retryable=False,
        )

    return NormalizedGenerationError(
        code=raw_code or "GENERATION_ERROR",
        message=raw_message,
        category="provider_or_system",
        guidance="请根据错误信息调整参数；若重复出现，请联系管理员。",
        provider_error_code=provider_code,
        retryable=None,
    )
