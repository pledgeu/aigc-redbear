"""Fixed retail price per music job; reserve verified supplier costs separately."""
from copy import deepcopy

from applications.hidata_backend.shared.providers import token6688_audio as audio
from applications.hidata_backend.shared.providers.token6688 import Token6688Error
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def quoted_config(config, params, files, prompt):
    if files:
        raise BusinessException("Suno 当前仅支持文字生成音乐，请移除参考素材", 422)
    try:
        reserve = audio.estimate(audio.build_params({**params, "text": prompt}))
    except Token6688Error as exc:
        raise BusinessException(str(exc), exc.status) from exc
    result = deepcopy(config)
    rule = {"strategy": "provider_quote", "quote_amount_cny": str(reserve)}
    result.update(currency="CNY", cost_basis="effective", quote_rule=rule.copy(), settlement_rule=rule.copy())
    return result
