"""Stop a rejected Canvas intent without disturbing an accepted or newer run."""
from copy import deepcopy
import re

from ..utils.dreamkey_errors import IMAGE_RATIO_NOTICE


def rejection_message(message):
    """Persist only known user-actionable input errors, never raw provider data."""
    if message in {
        IMAGE_RATIO_NOTICE,
        "参考素材格式不符合 Seedance 2.5 要求",
        "参考素材超过 Seedance 2.5 文件大小限制",
        "参考音频和视频的单段时长需为 2–30 秒",
        "已连接参考图，请选择参考模式或断开图片连线。",
        "请检查首帧和尾帧图片是否已上传。",
        "当前视频线路暂不可用，请切换模型或稍后再试。",
        "所选生成模式与参考素材角色不一致",
        "参考音频必须同时提供图片或视频",
        "参考音视频缺少时长，请重新上传素材",
        "已选渠道不支持当前比例、时长、清晰度或素材组合，请调整参数",
    } or re.fullmatch(r"参考(?:音频|视频)总?时长超过[0-9]{1,4}(?:[.][0-9]{1,3})?秒，请裁剪后重试。", message or ""):
        return message
    return "当前算力紧张，请稍后重试。"


def rejected_node(node, request_key, message):
    if not request_key or (node.get('data') or {}).get('generationRequestKey') != request_key:
        return None
    if any(container.get(key) for container in (node, node.get('outputs') or {}, node.get('data') or {})
           for key in ('taskId', 'task_id', 'generation_task_id')):
        return None
    result = deepcopy(node)
    result.update(status='failed', error=message)
    data = result.setdefault('data', {})
    for key in ('generationRequestKey', 'generationRequestedAt', 'generationStartedAt',
                'generationSubmissionStartedAt', 'generationRecoveryAttempt', 'generationProgress',
                'generationQueueWaitSeconds', 'generationPrompt', 'generationAppliedKey', 'submittedAt'):
        data.pop(key, None)
    data['generationStage'] = 'submission_rejected'
    return result
