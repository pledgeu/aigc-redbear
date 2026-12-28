"""Local prompt editing only. Paid generation always uses the quoted task flow."""
import re
from typing import Any

from applications.hidata_aiend.src.utils.exception import BusinessException


async def polish_prompt(payload: dict[str, Any]) -> dict[str, Any]:
    raw_prompt = str(payload.get("prompt") or "").strip()
    if not raw_prompt:
        raise BusinessException("提示词不能为空", 422)
    mode = str(payload.get("mode") or "text")
    context = dict(payload.get("context")) if isinstance(payload.get("context"), dict) else {}
    if payload.get("reference_count") is not None and context.get("reference_count") is None:
        context["reference_count"] = payload["reference_count"]
    return {
        "prompt": _local_polish(raw_prompt, mode=mode, context=context) or raw_prompt,
        "original_prompt": raw_prompt, "model": "本地润色", "model_id": "local",
        "requested_model_id": "", "provider": "local", "mode": mode, "fallback_used": True, "error": "",
    }


def _local_polish(raw_prompt: str, *, mode: str, context: dict[str, Any]) -> str:
    profile = _mode_profile(mode, context)
    parts = [
        raw_prompt.strip(),
        profile["intent"],
        profile["subject"],
        profile["composition"],
        profile["style"],
        profile["motion"],
        profile["reference"],
        profile["quality"],
        profile["negative"],
    ]
    return _clean_output("，".join(dict.fromkeys(item for item in parts if item)))


def _mode_profile(mode: str, context: dict[str, Any]) -> dict[str, str]:
    reference_count = _reference_count(context)
    reference_note = (
        f"明确使用 {reference_count} 个参考素材，保持主体身份、外观、色彩和构图关系一致"
        if reference_count
        else "无参考素材时，补足主体外观、场景和风格锚点"
    )
    if mode == "video":
        generation_mode = str(context.get("generation_mode") or context.get("video_reference_mode") or "")
        mode_note = {
            "t2v": "按文生视频组织镜头，不依赖参考图",
            "i2v": "以首帧为视觉锚点，保持主体和场景连续",
            "r2v": "综合多张参考图，保持角色/产品一致性",
            "first_frame": "以首帧为起点推进动作",
            "first_last": "规划从首帧到尾帧的自然过渡",
            "omni_reference": "融合多参考素材的主体、风格和构图",
        }.get(generation_mode, "按当前参考模式组织镜头和主体关系")
        return {
            "intent": f"视频生成，{mode_note}",
            "subject": "主体身份稳定，关键外观特征、服装、产品包装和品牌元素前后一致",
            "composition": "按时间顺序描述镜头，包含开场、中段动作、结尾画面，镜头运动自然",
            "style": "电影级光影，商业广告质感，色彩统一，真实材质和空间纵深",
            "motion": "动作节奏清晰，运动连贯，避免突兀切换",
            "reference": reference_note,
            "quality": "高清、稳定、无抖动、无畸变、主体不漂移、细节清晰",
            "negative": "避免文字水印、乱码字幕、额外肢体、脸部变形、主体闪烁、风格突变、画面撕裂",
        }
    if mode == "image":
        edit_mode = str(context.get("image_edit_mode") or context.get("generation_mode") or "")
        edit_note = "图片编辑，严格保留参考图主体和关键结构" if edit_mode in {"edit", "image_edit", "edit_image"} else "图片生成，补足完整视觉设定"
        return {
            "intent": edit_note,
            "subject": "主体明确突出，外观、材质、颜色、表情或产品卖点描述具体",
            "composition": "构图稳定，前中后景层次清晰，视角和焦段明确",
            "style": "商业摄影质感，真实光影，高级配色，画面干净",
            "motion": "",
            "reference": reference_note,
            "quality": "高分辨率，细节锐利，材质真实，边缘干净，适合成片展示",
            "negative": "避免文字水印、Logo 错字、畸形手指、脸部崩坏、主体缺失、过曝、低清晰度",
        }
    return {
        "intent": "文本梳理，输出可被下游节点直接理解的创作需求",
        "subject": "保留目标、主体、受众、风格、限制条件和交付要求",
        "composition": "按任务目标组织信息，逻辑清楚，重点靠前",
        "style": "表达专业、简洁、可执行",
        "motion": "",
        "reference": reference_note,
        "quality": "信息完整、无歧义、可直接传递给后续生成节点",
        "negative": "避免空泛描述、互相矛盾的要求、无依据扩写",
    }


def _reference_count(context: dict[str, Any]) -> int:
    explicit = context.get("reference_count")
    if isinstance(explicit, int):
        return max(0, explicit)
    references = context.get("reference_images")
    if isinstance(references, list):
        return len(references)
    if references:
        return 1
    return 0


def _clean_output(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:\w+)?\s*|\s*```$", "", text).strip()
    text = re.sub(r"^(?:优化后的提示词|提示词|最终提示词|输出|结果)[:：\s]*", "", text).strip()
    text = re.sub(r"\s*\n+\s*", "，", text)
    text = re.sub(r"[，,]\s*[，,]+", "，", text)
    return text.strip(" ，,")
