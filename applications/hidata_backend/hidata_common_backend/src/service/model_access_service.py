"""Live model visibility and provider routing policies, without schema changes."""

from applications.hidata_backend.shared.providers import hispeed
import hashlib
from copy import copy, deepcopy
from types import SimpleNamespace
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,
    AiProvider,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

FAMILY_ROUTES = {
    "seedance2.0": {
        "huoshanfangzhou": ("doubao-seedance-2-0",),
        "rayix": ("rayix-seedance-2-0",),
    },
    "seedance2.5": {
        "jinchuan": ("jinchuan-seedance-2-5",),
        "xiaojuzi": ("xiaojuzi-seedance-2-5-full",),
    },
    "image2": {
        "wavespeed": ("gpt-image-2-text-to-image", "gpt-image-2-image-edit"),
        "azure_openai": (
            "azure-gpt-image-2-text-to-image",
            "azure-gpt-image-2-image-edit",
        ),
        "apiyi": ("gpt-image-2-text-to-image", "gpt-image-2-image-edit"),
    },
    "image2.5": {
        "wavespeed": ("gpt-image-2-5-text-to-image", "gpt-image-2-5-image-edit"),
        "azure_openai": (
            "azure-gpt-image-2-5-text-to-image",
            "azure-gpt-image-2-5-image-edit",
        ),
        "apiyi": ("gpt-image-2-5-text-to-image", "gpt-image-2-5-image-edit"),
    },
    "minimax-h3": {
        "minimax": ("minimax-h3",),
        "osprey": ("osprey-minimax-h3",),
        "rayix": ("rayix-minimax-h3",),
        "tencent_tokenhub": ("tencent-minimax-h3",),
    },
}
FAMILY_NAMES = {
    "seedance2.0": "Seedance2.0",
    "seedance2.5": "seedance2.5",
    "image2": "Image2",
    "image2.5": "Image2.5",
    "minimax-h3": "MiniMax H3",
}
# Provider-specific codes keep prices and accepted task identities separate.
FAMILY_ROUTES["seedance2.0"]["jinchuan"] = ("jinchuan-seedance-2-0",)
FAMILY_ROUTES["minimax-h3"]["jinchuan"] = ("jinchuan-minimax-h3",)
for _family, _source, _provider, _target, _name in (
    ("seedance2.0-fast", "doubao-seedance-2-0-fast", "huoshanfangzhou", "jinchuan-seedance-2-0-fast", "SD2.0-fast"),
    ("seedance2.0-mini", "doubao-seedance-2-0-mini", "huoshanfangzhou", "jinchuan-seedance-2-0-mini", "SD2.0-mini"),
    ("wan3.0", "wan3-0-video", "alibailian", "jinchuan-wan-3-0", "Wan 3.0"),
    ("kling4", "kling-4-0", "keling", "jinchuan-kling-4", "Kling4"),
):
    FAMILY_ROUTES[_family] = {_provider: (_source,), "jinchuan": (_target,)}
    FAMILY_NAMES[_family] = _name

# Stable official routes preserve the existing standard/Fast/Mini product families.
from applications.hidata_backend.shared.providers.token6688_video import STABLE_MODELS, STABLE_PROVIDER
from applications.hidata_backend.shared.providers import happywan
FAMILY_ROUTES["happywan"] = {
    STABLE_PROVIDER: (happywan.SOURCE_CODE,), "alibailian": (happywan.MODEL_CODE,),
}
FAMILY_NAMES["happywan"] = "HappyWan"
FAMILY_ROUTES["happywan-prime"] = {"alibailian": (happywan.PRIME_MODEL_CODE,)}
FAMILY_NAMES["happywan-prime"] = "HappyWan 快速版"
for _code, _spec in STABLE_MODELS.items():
    if _spec.get("preferred_family"):
        FAMILY_ROUTES[_spec["preferred_family"]][STABLE_PROVIDER] = (_code,)

ROUTE_KEY = "model_provider_route.seedance2.0"

for _family, _name in (("nano-banana-2", "Nano Banana 2"),
                       ("nano-banana-pro", "Nano Banana Pro"),
                       ("nano-banana-2-1", "Nano Banana 2.1")):
    FAMILY_ROUTES[_family] = {
        provider: tuple(f"{_family}-{mode}" for mode in ("text-to-image", "image-edit"))
        for provider in ("wavespeed", "apiyi")
    }
    FAMILY_NAMES[_family] = _name


# Mode slots are aligned across providers. Only WaveSpeed has source-video
# editing, extension and multi-image reference endpoints on the base family.
GROK_ROUTES = {
    "grok-image": {"apiyi": ("grok-image",), "wavespeed": ("ws-grok-image",)},
    "grok-image-quality": {"apiyi": ("grok-image-quality",), "wavespeed": ("ws-grok-image-quality",)},
    "grok-image-2-0": {"apiyi": ("grok-image-2-0",), "wavespeed": ("ws-grok-image-2-0", "ws-grok-image-2-0-edit")},
    "grok-video": {"apiyi": ("grok-video",), "wavespeed": (
        "ws-grok-video", "ws-grok-video-edit", "ws-grok-video-extend", "ws-grok-video-reference",
    )},
    "grok-video-1-5": {"apiyi": ("grok-video-1-5",), "wavespeed": ("ws-grok-video-1-5", "ws-grok-video-1-5-reference")},
    "grok-video-1-5-lite": {"apiyi": ("grok-video-1-5-lite",)},
}
FAMILY_ROUTES.update(GROK_ROUTES)
FAMILY_NAMES.update({'grok-image': 'Grok Image', 'grok-image-quality': 'Grok Image Quality',
                     'grok-image-2-0': 'Grok Image 2.0', 'grok-video': 'Grok Video',
                     'grok-video-1-5': 'Grok Video 1.5', 'grok-video-1-5-lite': 'Grok Video 1.5 Lite'})


def route_model(routes, provider, mode):
    """Resolve shared product codes without rewriting catalog ownership/prices."""
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper
    codes = routes.get(provider, ())
    if mode >= len(codes):
        return None
    code = codes[mode]
    candidate = AiMapper.get_enabled_model_by_code(code)
    if candidate and candidate.provider and candidate.provider.code == provider:
        return candidate
    if sum(code in values for values in routes.values()) < 2:
        return None
    target = AiProvider.objects.filter(code=provider, status=1).first()
    if target is None:
        return None
    if candidate is None:
        candidate = AiModel.objects.select_related("provider").filter(code=code, status=1).first()
    if candidate is None:
        return None
    # These legacy models are not registered apps, so Django's pickle-based
    # copy() cannot resolve them. Isolate model state and its FK cache directly.
    routed = type(candidate).__new__(type(candidate))
    routed.__dict__.update(candidate.__dict__)
    if hasattr(candidate, "_state"):
        routed._state = copy(candidate._state)
        routed._state.fields_cache = dict(candidate._state.fields_cache)
    routed.provider = target
    return routed


def _canonical_seedance25_model(model, family):
    """Attach the shared public identity and pricing to a routed descriptor."""
    if family != "seedance2.5":
        return model
    from applications.hidata_backend.hidata_common_backend.src.config.jinchuan_models import (
        pricing as jinchuan_pricing,
    )
    from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import (
        FULL_MODEL_CODE,
    )

    if isinstance(model, SimpleNamespace):
        routed = SimpleNamespace(**vars(model))
    else:
        routed = type(model).__new__(type(model))
        routed.__dict__.update(model.__dict__)
        if hasattr(model, "_state"):
            routed._state = copy(model._state)
            routed._state.fields_cache = dict(model._state.fields_cache)
    routed.name = getattr(model, "name", None) or "seedance2.5"
    routed.pricing_config = deepcopy(jinchuan_pricing("jinchuan-seedance-2-5"))
    routed.default_params = {"resolution": "480p", "ratio": "16:9", "duration": 4}
    routed.pricing_model_code = "jinchuan-seedance-2-5"
    routed.capability_model_code = FULL_MODEL_CODE
    return routed


def family_routes(family):
    if hispeed.uses_hispeed_catalog() or family not in FAMILY_ROUTES:
        raise BusinessException("不支持的模型家族", status_code=404)
    return FAMILY_ROUTES[family]


def route_key(family):
    family_routes(family)
    return "model_provider_route." + family


def model_family(code):
    if hispeed.uses_hispeed_catalog():
        return None, 0
    if code == "seedance2.5":
        return code, 0
    for family, providers in FAMILY_ROUTES.items():
        for codes in providers.values():
            if code in codes:
                return family, codes.index(code)
    return None, 0


ROUTES = {
    "huoshanfangzhou": "doubao-seedance-2-0",
    "rayix": "rayix-seedance-2-0",
}


class ModelAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_hidden: bool = False
    allowed_user_ids: list[int] = Field(default_factory=list, max_length=10000)
    hidden_user_ids: list[int] = Field(default_factory=list, max_length=10000)

    @model_validator(mode="after")
    def validate_ids(self):
        if any(value <= 0 for value in self.allowed_user_ids + self.hidden_user_ids):
            raise ValueError("用户 ID 必须为正整数")
        if self.allowed_user_ids and self.hidden_user_ids:
            raise ValueError("指定可用与隐藏用户不可同时设置")
        return self


class ProviderPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled_provider_codes: list[str] = Field(min_length=1, max_length=10)
    primary_provider_code: str
    strategy: Literal["priority", "round_robin"] = "priority"
    cooldown_seconds: int = Field(default=60, ge=0, le=3600, strict=True)

    @model_validator(mode="after")
    def validate_primary(self):
        if self.primary_provider_code not in self.enabled_provider_codes:
            raise ValueError("首选服务商必须已允许")
        if len(set(self.enabled_provider_codes)) != len(self.enabled_provider_codes):
            raise ValueError("服务商不可重复")
        return self


def access_key(code):
    return "model_access:" + hashlib.sha256(code.encode()).hexdigest()[:40]


def read_access(code):
    row = SystemConfig.objects.filter(config_key=access_key(code), status=1).first()
    return ModelAccess.model_validate(row.config_value) if row else ModelAccess()


def catalog_excluded_codes(user_id):
    """Read live policies before applying pagination; never share a user's ACL cache."""
    values = {
        row.config_key: ModelAccess.model_validate(row.config_value)
        for row in SystemConfig.objects.filter(
            config_key__startswith="model_access:", status=1
        )
    }
    excluded = [
        code
        for code in (AiModel.objects.values_list("code", flat=True) if values else [])
        if not is_allowed(values.get(access_key(code), ModelAccess()), user_id)
    ]
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import (
        AiMapper,
    )

    if hispeed.uses_hispeed_catalog():
        return excluded
    for family, routes in FAMILY_ROUTES.items():
        policy = (
            read_provider_policy()
            if family == "seedance2.0"
            else read_provider_policy(family)
        )
        if not policy:
            continue
        ordered = [policy.primary_provider_code] + [
            p
            for p in policy.enabled_provider_codes
            if p != policy.primary_provider_code
        ]
        # Collapse generation and edit independently. Never route an edit to a text model.
        for mode in range(max(map(len, routes.values()))):
            chosen = None
            codes = [values[mode] for values in routes.values() if mode < len(values)]
            for provider in ordered:
                values = routes.get(provider, ())
                if mode >= len(values):
                    continue
                candidate = route_model(routes, provider, mode)
                if (
                    candidate
                    and candidate.provider
                    and candidate.provider.code == provider
                    and candidate.code not in excluded
                ):
                    chosen = candidate.code
                    break
            excluded.extend(code for code in codes if code != chosen)
    return list(set(excluded))


def is_allowed(access, user_id):
    return (
        not access.is_hidden
        and user_id not in access.hidden_user_ids
        and (not access.allowed_user_ids or user_id in access.allowed_user_ids)
    )


def validate_model_access(user_id, model):
    if not is_allowed(read_access(model.code), user_id):
        raise BusinessException("模型不可用", status_code=403)


def read_provider_policy(family="seedance2.0"):
    row = SystemConfig.objects.filter(config_key=route_key(family), status=1).first()
    return ProviderPolicy.model_validate(row.config_value) if row else None


def provider_policy_report(family="seedance2.0"):
    from applications.hidata_backend.hidata_common_backend.src.service.model_route_runtime import cooldown_remaining
    from applications.hidata_backend.hidata_common_backend.src.utils.model_display import model_display_name
    routes = family_routes(family)
    policy = read_provider_policy(family)
    enabled = policy.enabled_provider_codes if policy else list(routes)
    primary = policy.primary_provider_code if policy else next(iter(routes))
    ordered = [primary] + [provider for provider in enabled if provider != primary]
    models = {
        m.code: m
        for m in AiModel.objects.select_related("provider").filter(
            code__in=[code for codes in routes.values() for code in codes]
        )
    }
    items = []
    providers = {p.code: p for p in AiProvider.objects.filter(code__in=list(routes))}
    for provider, codes in routes.items():
        code = codes[0]
        model = models.get(code)
        provider_row = providers.get(provider)
        provider_ok = bool(provider_row and provider_row.status == 1)
        model_ok = all(
            bool(
                models.get(item)
                and models[item].status == 1
                and (sum(item in values for values in routes.values()) > 1
                     or (models[item].provider and models[item].provider.code == provider))
            )
            for item in codes
        )
        items.append(
            {
                "provider_code": provider,
                "provider_name": provider_row.name
                if provider_row
                else provider,
                "model_code": code,
                "model_codes": list(codes),
                "cooldown_seconds_by_mode": [
                    cooldown_remaining(family, mode, provider)
                    if policy and policy.cooldown_seconds else 0
                    for mode in range(len(codes))
                ],
                "enabled": provider in enabled,
                "priority": ordered.index(provider) + 1 if provider in ordered else None,
                "provider_available": provider_ok,
                "model_available": model_ok,
                "available": provider_ok and model_ok,
            }
        )
    return {
        "family_code": family,
        "display_name": model_display_name(FAMILY_NAMES[family]),
        "strategy": policy.strategy if policy else "priority",
        "cooldown_seconds": policy.cooldown_seconds if policy else 60,
        "supported_strategies": ["priority", "round_robin"],
        "supported_features": ["priority_cooldown", "ordered_fallback"],
        "primary_provider_code": primary,
        "enabled_provider_codes": enabled,
        "routes": items,
        "configured": policy is not None,
    }


def select_generation_model(user_id, requested_code, *, task_type=None, generation_mode=None, input_roles=()):
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import (
        AiMapper,
    )

    if hispeed.uses_hispeed_catalog() and not requested_code.startswith(hispeed.PREFIX):
        raise BusinessException("请从当前模型目录重新选择模型", status_code=404)
    if not is_allowed(read_access(requested_code), user_id):
        raise BusinessException("模型不可用", status_code=403)
    requested = AiMapper.get_enabled_model_by_code(requested_code)
    if hispeed.uses_hispeed_catalog() and requested:
        meta = (requested.pricing_config or {}).get(hispeed.PROVIDER_CODE)
        if (not requested.provider or not hispeed.is_allowed(requested.provider.code, requested_code)
                or not meta or hispeed.local_code(meta["id"]) != requested_code):
            raise BusinessException("当前应用的模型目录未同步", status_code=503)
        return requested
    # A restricted model must never bypass ACL by choosing an alternate provider.
    if requested:
        validate_model_access(user_id, requested)
        from ..utils.open_image_context import uses_published_route
        if uses_published_route(requested):
            return requested
    elif model_family(requested_code)[0] is None:
        raise BusinessException("模型不存在或已禁用", status_code=404)
    family, mode = model_family(requested_code)
    if mode == 0 and family in {"grok-video", "grok-video-1-5", "grok-image-2-0"}:
        # Old canvases store a family code. Route explicit editing/extension or
        # multi-image reference requests to the matching operation under its policy.
        target = None
        if family == "grok-video" and task_type == "video_to_video":
            target = "ws-grok-video-extend" if generation_mode == "video_extend" else "ws-grok-video-edit"
        elif family.startswith("grok-video") and task_type == "image_to_video" and input_roles and set(input_roles) == {"reference_image"}:
            target = "ws-" + family + "-reference"
        elif family == "grok-image-2-0" and task_type == "image_to_image":
            target = "ws-grok-image-2-0-edit"
        if target:
            return select_generation_model(user_id, target)
    routes = family_routes(family) if family else {}
    policy = (
        (
            read_provider_policy()
            if family == "seedance2.0"
            else read_provider_policy(family)
        )
        if family
        else None
    )
    if not policy:
        if not requested:
            # A canonical family code is a public alias.  Pick the first
            # available provider until an administrator saves an explicit
            # policy, so a freshly deployed catalog remains usable.
            if family:
                for provider in routes:
                    candidate = route_model(routes, provider, mode)
                    if (
                        candidate
                        and candidate.provider
                        and candidate.provider.code == provider
                        and is_allowed(read_access(candidate.code), user_id)
                    ):
                        return _canonical_seedance25_model(candidate, family)
            raise BusinessException("模型不存在或已禁用", status_code=404)
        return requested
    # Choose the initial provider; execution can fail over within this policy.
    ordered = [policy.primary_provider_code] + [
        p for p in policy.enabled_provider_codes if p != policy.primary_provider_code
    ]
    for provider in ordered:
        codes = routes.get(provider, ())
        if mode >= len(codes):
            continue
        candidate = route_model(routes, provider, mode)
        if (
            candidate
            and candidate.provider
            and candidate.provider.code == provider
            and is_allowed(read_access(candidate.code), user_id)
        ):
            return _canonical_seedance25_model(candidate, family)
    raise BusinessException("允许的服务商当前不可用", status_code=503)


def select_fallback_model(user_id, requested_code, attempted_providers):
    """Resolve an execution route without changing the accepted model or price."""
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import (
        AiMapper,
    )

    family, mode = model_family(requested_code)
    if not family or not is_allowed(read_access(requested_code), user_id):
        return None
    routes = family_routes(family)
    policy = read_provider_policy(family)
    ordered = list(routes)
    if policy:
        ordered = [policy.primary_provider_code] + [
            provider for provider in policy.enabled_provider_codes
            if provider != policy.primary_provider_code
        ]
    if policy:
        from applications.hidata_backend.hidata_common_backend.src.service.model_route_runtime import order_candidates
        candidates = []
        for provider in ordered:
            if provider in attempted_providers:
                continue
            candidate = route_model(routes, provider, mode)
            if candidate and is_allowed(read_access(candidate.code), user_id):
                candidates.append(_canonical_seedance25_model(candidate, family))
        healthy = order_candidates(family, mode, candidates, ignore_cooldown=not policy.cooldown_seconds)
        return healthy[0] if healthy else None
    for provider in ordered:
        codes = routes.get(provider, ())
        if provider in attempted_providers or mode >= len(codes):
            continue
        code = codes[mode]
        if not is_allowed(read_access(code), user_id):
            continue
        candidate = AiMapper.get_enabled_model_by_code(code)
        if candidate and candidate.provider and candidate.provider.code == provider:
            return _canonical_seedance25_model(candidate, family)
        # WaveSpeed/APIYI share globally unique product codes in ai_models.
        # Resolve their provider independently; this descriptor is execution-only.
        shared = sum(code in values for values in routes.values()) > 1
        if shared and AiModel.objects.filter(code=code, status=1).exists():
            enabled_provider = AiProvider.objects.filter(code=provider, status=1).first()
            if enabled_provider:
                return _canonical_seedance25_model(
                    SimpleNamespace(code=code, provider=enabled_provider), family
                )
    return None


def select_initial_execution_model(user_id, model, compatible):
    """Allocate once when creating a task; quotations keep their stable model/price.

    Compatibility is evaluated with actual payloads by the caller. A model family
    alone is insufficient evidence that two channels accept the same request.
    """
    from ..utils.open_image_context import uses_published_route
    if uses_published_route(model):
        return model
    family, mode = model_family(model.code)
    policy = read_provider_policy(family) if family else None
    if not policy:
        return model
    validate_model_access(user_id, model)
    routes = family_routes(family)
    ordered = [policy.primary_provider_code] + [
        provider for provider in policy.enabled_provider_codes
        if provider != policy.primary_provider_code
    ]
    candidates = []
    for provider in ordered:
        candidate = route_model(routes, provider, mode)
        if candidate and is_allowed(read_access(candidate.code), user_id):
            candidate = _canonical_seedance25_model(candidate, family)
            if compatible(candidate):
                candidates.append(candidate)
    from applications.hidata_backend.hidata_common_backend.src.service.model_route_runtime import order_candidates
    healthy = order_candidates(family, mode, candidates, rotate=policy.strategy == "round_robin", ignore_cooldown=not policy.cooldown_seconds)
    if not healthy:
        raise BusinessException("没有兼容且可用的服务商渠道，渠道可能正在冷却，请稍后重试", status_code=503)
    return healthy[0]
