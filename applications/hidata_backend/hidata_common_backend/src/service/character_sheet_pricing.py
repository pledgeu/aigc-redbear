"""Fixed Image2 recipe. The browser never sets the price or settlement amount."""
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

POINTS = 80
PROMPT = "以唯一参考图为身份和服装标准，制作一张严格对齐的正方形白底角色设定表。全图无文字、标题、边框、间距或水印。上方占总高 44%，等宽三栏：左栏是正面头像特写，中栏是从头到脚的正面全身，右栏是三行三列九种不同表情的同一人头像。下方占总高 56%，横贯全宽：左半部并列正面、侧面和背面全身，右半部两行三列展示六个角度的头部特写。各栏内容完整不跨界，始终保持相同的五官、发型、服饰和配件。"


def is_character_sheet(params, input_files, prompt, model_code):
    context = params.get("canvas_context")
    if not isinstance(context, dict) or not str(context.get("node_id", "")).startswith("character-sheet-"):
        return False
    if not (
        model_code in {"gpt-image-2-image-edit", "azure-gpt-image-2-image-edit"}
        and prompt == PROMPT
        and [f.get("role") for f in input_files] == ["reference_image"]
        and params.get("quality") == "low" and params.get("ratio") == "1:1"
        and (params.get("resolution") or params.get("size")) == "2k"
        and all(params.get(k, "2k") == "2k" for k in ("size", "resolution"))
        and all(str(params.get(k, 1)) == "1" for k in ("n", "max_images", "num_images", "batch_size"))
        and params.get("output_format", "png") in ("png", "webp", "jpeg")
    ):
        raise BusinessException(message="角色多视图仅支持固定的 Image2 单图方案", status_code=422)
    return True
