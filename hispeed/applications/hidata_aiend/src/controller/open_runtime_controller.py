"""Token6688 catalog/runtime envelope; no customer-selected URL or credential."""
import json
import re
from decimal import DecimalException, ROUND_CEILING, localcontext

from pydantic import Field
from fastapi import APIRouter, Depends, Form, UploadFile, File

from .open_image_controller import service_auth
from .open_media_controller import ProbeRequest, _request, runtime_job as runtime_job
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_backend.shared.providers.token6688 import amount, Token6688Error
from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot


router = APIRouter(prefix="/internal/open-media", dependencies=[Depends(service_auth)], include_in_schema=False)


class EstimateRequest(ProbeRequest):
    payload: dict = Field(default_factory=dict)


@router.post("/upload")
def upload(connection: str = Form(...), file: UploadFile = File(...)):
    try:
        conn = MediaConnectionSnapshot.model_validate_json(connection)
    except ValueError:
        raise BusinessException("素材供应商连接无效", 422) from None
    if conn.protocol != "token6688_runtime_v1":
        raise BusinessException("此连接不支持素材上传", 422)
    file.file.seek(0, 2)
    size = file.file.tell()
    file.file.seek(0)
    if not 0 < size <= 50 * 1024 * 1024:
        raise BusinessException("供应商文件上传限制为 50 MiB", 413)
    result = _request(conn, "POST", "/v1/files", files={"file": (file.filename, file.file, file.content_type)})
    from urllib.parse import urlsplit
    parsed = urlsplit(result.get("url", ""))
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in {443, None}:
        raise BusinessException("供应商尚未返回可用素材地址", 503)
    return success_response(data={"url": result["url"], "id": result.get("id")})


@router.post("/catalog")
def catalog(request: ProbeRequest):
    conn = request.connection
    models = _request(conn, "GET", "/v1/models")
    logical = _request(conn, "GET", "/v1/logical-models")
    cards = _request(conn, "GET", "/v1/skills/models")
    pricing = _request(conn, "GET", "/v1/skills/pricing?status=active")
    envelopes = ((models, "data"), (logical, "models"), (cards, "models"), (pricing, "models"))
    if any(not isinstance(body, dict) or not isinstance(body.get(field), list) for body, field in envelopes):
        raise BusinessException("供应商目录格式无效", 503)
    def is_complete(body, field):
        pagination = body.get("pagination")
        for metadata in (body, pagination if isinstance(pagination, dict) else {}):
            if (metadata.get("has_more") or metadata.get("next_cursor") or metadata.get("next_page")
                    or metadata.get("partial") is True or metadata.get("complete") is False):
                return False
            for name in ("total", "total_count"):
                if type(metadata.get(name)) is int and metadata[name] > len(body[field]):
                    return False
        return True
    complete = all(is_complete(body, field) for body, field in envelopes)
    # Some legacy chat/search aliases remain callable although their capability
    # and tariff cards return 404. Require both free routing and live pricing
    # before exposing the documented standard chat contract for such an alias.
    known_cards = {card["name"] for card in cards["models"]}
    known_prices = {price["name"] for price in pricing["models"]}
    for model in models["data"]:
        name = model.get("id")
        if (name in known_cards and name in known_prices) or model.get("category", model.get("type")) != "chat":
            continue
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", name):
            continue
        try:
            checked = _request(conn, "POST", "/api/v1/model-runtime/dry-run", {"model_id": name, "modality": "chat",
                "params": {"messages": [{"role": "user", "content": "hello"}], "max_tokens": 1}, "async": True})
            if checked.get("would_call_vendor") is not False or checked.get("model") != name:
                continue
            quote = _request(conn, "POST", "/v1/pricing-estimate", {"model": name, "modality": "chat",
                "params": {"input_tokens": 100, "output_tokens": 512}, "include_all_channels": True})
            if amount(quote.get("effective_total_rmb", 0)) <= 0:
                continue
        except (BusinessException, ValueError, Token6688Error):
            continue
        if name not in known_cards:
            cards["models"].append({"name": name, "type": "chat", "display_name": name,
                "description": "支持联网搜索的对话模型。" if "search" in name else "对话模型，支持文本生成。",
                "contract_source": "standard_chat_api_verified_dry_run", "param_schema": {}})
        if name not in known_prices:
            pricing["models"].append({"name": name, "type": "chat", "mode": "live_provider_quote"})
    return success_response(data={"models": models["data"], "logical": logical["models"],
        "cards": cards["models"], "pricing": pricing["models"], "complete": complete})


@router.post("/estimate")
def estimate(request: EstimateRequest):
    conn, body = request.connection, request.payload
    if conn.protocol != "token6688_runtime_v1" or body.get("model_id") != conn.upstream_model:
        raise BusinessException("报价模型与连接不符", 422)
    params = dict(body.get("params") or {})
    if conn.catalog["category"] in {"embedding", "rerank"}:
        # These documented synchronous endpoints are absent from pricing-estimate.
        # Fetch this account's live tariff and reserve a conservative token bound.
        tariff = _request(conn, "GET", "/v1/skills/models/" + conn.upstream_model + "/pricing?status=active")
        try:
            channels = tariff["channel_groups"]
            if not isinstance(channels, list) or any(not isinstance(c, dict) for c in channels):
                raise ValueError()
            rates = [amount(c["user_price_per_million_input_rmb"]) for c in channels if c.get("is_active")]
            if not rates or max(rates) <= 0:
                raise ValueError()
            prompt = str(params.get(conn.prompt_field, ""))
            tokens = len(prompt.encode()) + 16
            if conn.catalog["category"] == "rerank":
                tokens = sum(len(str(doc).encode()) + len(prompt.encode()) + 1024 for doc in params.get("documents", []))
            with localcontext() as context:
                context.prec = 28
                context.rounding = ROUND_CEILING
                ceiling = max(rates) * tokens / 1_000_000
        except (KeyError, TypeError, ValueError, Token6688Error, DecimalException):
            raise BusinessException("供应商向量模型原价不可用", 503) from None
        return success_response(data={"required_freeze_rmb": str(ceiling), "max_effective_total_rmb": str(ceiling),
            "effective_total_rmb": str(ceiling), "source": "supplier_live_token_tariff", "estimated_input_tokens": tokens})
    if conn.catalog["category"] == "chat":
        # Reserve a conservative byte-based token ceiling; never price a token
        # model as a flat call. The completed task's paid receipt is authoritative.
        params.update(input_tokens=len(json.dumps(params, ensure_ascii=False).encode()) + 256,
                      output_tokens=params.get("max_tokens", 512))
    result = _request(conn, "POST", "/v1/pricing-estimate", {"model": conn.upstream_model,
        "modality": conn.catalog["category"], "params": params, "include_all_channels": True})
    return success_response(data=result)
