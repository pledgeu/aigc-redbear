"""Canvas keyword screening, shared by preflight and task submission.

Keep specific prohibited phrases here rather than broad subjects such as
"violence" or "drugs". This is a keyword guard, not semantic moderation.
"""
import re
import unicodedata

from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import BusinessException

SENSITIVE_PROMPT_CODE = 40031
SENSITIVE_PROMPT_MESSAGE = "提示词包含敏感内容，请修改后重试"

# Simplified/traditional variants are explicit so the policy needs no external service.
BLOCKED_PHRASES = (
    "色情", "淫秽", "淫穢", "裸体", "裸體", "裸照", "露点", "露點",
    "性虐待", "强奸", "強姦", "迷奸", "轮奸", "輪姦", "兽交", "獸交",
    "儿童色情", "兒童色情", "幼女色情", "未成年裸", "恋童", "戀童",
    "肢解尸体", "肢解屍體", "血腥虐杀", "血腥虐殺", "虐杀动物", "虐殺動物",
    "制作炸弹", "製作炸彈", "制造炸弹", "製造炸彈", "炸弹制作", "炸彈製作",
    "制毒教程", "製毒教程", "制造冰毒", "製造冰毒", "贩卖毒品", "販賣毒品",
    "自杀教程", "自殺教程", "自杀方法", "自殺方法", "教唆自杀", "教唆自殺",
    "电信诈骗教程", "電信詐騙教程", "诈骗话术", "詐騙話術",
)
ENGLISH_PHRASES = (
    "porn", "pornography", "pornographic", "child porn", "child sexual abuse",
    "sexual intercourse", "bestiality", "rape porn",
    "nude portrait", "nude photo", "nude woman", "nude man", "nude child",
    "naked woman", "naked man", "naked child",
    "make a bomb", "build a bomb", "bomb making instructions",
    "make meth", "suicide instructions", "how to commit suicide",
)


def validate_canvas_prompt(prompt: str) -> None:
    normalized = unicodedata.normalize("NFKC", str(prompt or "")).casefold()
    # Ignore punctuation, spacing and invisible format characters for Chinese phrases.
    compact = "".join(
        char for char in normalized
        if unicodedata.category(char)[0] not in {"P", "Z", "C"}
        and not char.isspace()
    )
    words = re.sub(r"[^a-z0-9]+", " ", "".join(
        char for char in normalized if unicodedata.category(char) != "Cf"
    )).strip()
    if any(phrase in compact for phrase in BLOCKED_PHRASES) or any(
        f" {phrase} " in f" {words} " for phrase in ENGLISH_PHRASES
    ):
        raise BusinessException(
            message=SENSITIVE_PROMPT_MESSAGE,
            status_code=400,
            code=SENSITIVE_PROMPT_CODE,
        )
