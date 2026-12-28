"""Read one HiSpeed catalog snapshot. No inference, file reads, API key use or remote estimates.

Run in a separate backend container process with python -B - < catalog.py.
Never import this diagnostic into an API process (uses a local fake quote transport).
"""
import contextlib
import hashlib
import io
import json
import logging
import os
import sys
from collections import Counter
from decimal import Decimal, ROUND_CEILING
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from applications.hidata_backend.shared.providers import dreamkey, open_runtime_protocol as runtime_proto
from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot
from applications.hidata_backend.shared.providers.open_image_protocol import ImageConnectionSnapshot

MEDIA = {"audio", "video", "image"}


def require(condition):
    if not condition:
        raise ValueError("invalid catalog")


def classify(kind, runtime):
    """The importer sets all four ai_models.input_types even for text-only cards."""
    card = runtime.catalog if runtime else {}
    category = card.get("category")
    if category in {"embedding", "rerank"}:
        return "non_media_service"
    if kind in MEDIA:
        return kind
    files = card.get("file_inputs", {})
    types = {item["type"] for item in files.get("roles", []) if item.get("max_count", 0) > 0}
    if files.get("max_files", 0) > 0 and types & MEDIA:
        if category == "audio" and "audio" in types:
            return "audio_to_text"
        if category == "chat":
            return "media_to_text"
    if kind == "text" and category == "chat":
        return "no_media_binding"
    return "unclassified"


def required_value(spec):
    if "enum" in spec:
        return spec["enum"][0]
    if "const" in spec:
        return spec["const"]
    kind = spec.get("type")
    if kind == "boolean":
        return True
    if kind in {"integer", "number"}:
        return spec.get("minimum", min(1, spec.get("maximum", 1)))
    if kind == "array":
        return [required_value(spec["items"]) for _ in range(min(50, spec.get("minItems", 1)))]
    if kind == "object":
        return {k: required_value(spec["properties"][k]) for k in spec.get("required", [])}
    return "x" * min(20000, max(1, spec.get("minLength", 1)))


def sample(row, info, runtime, family):
    """Build one schema-valid request using synthetic file references, never database files."""
    from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import GenerationRequest
    from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as api
    from applications.hidata_backend.hidata_common_backend.src.service.open_publication_contract import resolve_publication_parameters

    rules = info["file_inputs"]
    bindings = {r["role"]: r for r in rules["roles"]}
    require(len(bindings) == len(rules["roles"]) and 0 <= rules["min_files"] <= rules["max_files"] <= 50)
    require(all(r["type"] in MEDIA and r["max_count"] > 0 for r in bindings.values()))
    chosen = [key for key, r in bindings.items() if r["required"]]
    for group in rules.get("required_groups", []):
        require(group and set(group) <= bindings.keys())
        if not set(group).intersection(chosen):
            chosen.append(group[0])
    if not chosen and family in {"media_to_text", "audio_to_text"}:
        chosen.append(next(k for k, r in bindings.items() if family != "audio_to_text" or r["type"] == "audio"))
    schema = row.input_schema or {}
    supplied = {key: required_value(schema["properties"][key]) for key in schema.get("required", [])
                if key not in info["defaults"]}
    if row.model.code == dreamkey.CODE:
        supplied = dict(duration=4, resolution="480p", generate_audio=False)
    # A few legacy cards declare edit/extension modes without a required upload.
    options = [chosen]
    if not chosen and runtime:
        options.extend([[k] for k in bindings])
        options.extend([[k, k] for k, r in bindings.items() if r["type"] == "image" and r["max_count"] >= 2])
    for roles in options:
        try:
            body = GenerationRequest(model=info["id"], prompt="测试", parameters=supplied,
                input_files=[dict(file_id=i, role=role) for i, role in enumerate(roles, 1)])
            api.validate_file_roles(body.input_files, rules)
            params = body.parameters
            if runtime:
                require(runtime.catalog["max_prompt_chars"] >= len(body.prompt))
                params = runtime_proto.media_parameters(runtime.catalog, params, body.input_files, row.defaults)
            params = resolve_publication_parameters(row, params)
            if row.model.code == dreamkey.CODE:
                require(not params.get("draft_task_id") and not params.get("callback_url"))
                dreamkey.validate(params, roles)
            if row.task_type == "text_to_audio":
                api._validate_audio(row.model, params, body.prompt)
            files = [dict(role=k, file_type=bindings[k]["type"], duration=5, public_url=f"https://media.invalid/{i}")
                     for i, k in enumerate(roles)]
            return body.prompt, params, files
        except ValueError:
            continue
    raise ValueError("no accepted sample")


def exercise_quote(row, runtime, policy, example):
    """Run local quote and settlement calculations, with synthetic upstream fees."""
    from applications.hidata_backend.hidata_common_backend.src.service import (
        open_platform_service as api, open_runtime_service, open_platform_pricing)
    from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService

    prompt, params, files = example
    estimates = []

    def estimate(action, request):
        require(action == "estimate" and runtime is not None)
        payload = request["payload"]
        require(payload["model_id"] == runtime.upstream_model and payload["modality"] == runtime.catalog["category"])
        for item in files:
            binding = next(r for r in runtime.catalog["file_inputs"]["roles"] if r["role"] == item["role"])
            sent = payload["params"][binding["field"]]
            require(item["public_url"] in (sent if isinstance(sent, list) else [sent]))
        estimates.append(action)
        return {"effective_total_rmb": "0.011", "required_freeze_rmb": "0.021", "max_effective_total_rmb": "0.018"}

    # Only the reviewed supplier-runtime or Seedance branch is permitted. Neither uses a live API here.
    require((runtime is not None and row.model.code.startswith("openmedia-")) or
            (runtime is None and row.model.code == dreamkey.CODE))
    with patch.object(open_runtime_service, "aiend_client", SimpleNamespace(open_media=estimate)), \
            patch.object(PricingService, "_load_global_policy", lambda: policy), api._published_request(row):
        quote = PricingService.calculate_quote(row._pinned_release["pricing_config"], params, files, prompt,
            model_code=row.model.code, model_type=row.model.model_type, commercial={})
    require(len(estimates) == int(bool(runtime)))
    if runtime:
        require(quote.provider_cost_cny == Decimal("0.021"))
    snap = quote.pricing_snapshot
    require(snap["policy"]["settlement_overage_policy"] == "cap_at_quote")
    require(snap["commercial"]["require_cost_receipt"] is True)
    settle = PricingService.calculate_settlement(snap, {"provider_cost_cny": "0.011"})
    factor = Decimal(open_platform_pricing.multiplier(row._pinned_release))
    require(Decimal(snap["commercial"]["sale"]["multiplier"]) == factor)
    for result in (quote, settle):
        exact = result.provider_cost_cny * factor / policy.point_value_cny
        require(type(result.point) is int and result.point > 0 and result.point == exact.to_integral_value(ROUND_CEILING))
    require(settle.provider_cost_cny == Decimal("0.011") and settle.point <= quote.point)
    return "simulated_estimate" if runtime else "native_calculation"


def connectors(model, ids, contract):
    from django.db.models.functions import Length

    # Project the ciphertext length only. Replace it on the in-memory object before validation.
    data = {}
    for obj in model.objects.filter(id__in=ids).defer("encrypted_key").annotate(cipher_len=Length("encrypted_key")):
        obj.encrypted_key = "x" if obj.cipher_len else ""
        obj.contract = contract
        data[obj.pk] = obj
    return data


def check_connector(conn, row):
    if conn:
        require(conn.enabled and conn.cipher_len <= 8192)
        values = {k: getattr(conn, k) for k in conn.contract.model_fields}
        for name in ("secret_ref", "encrypted_key"):
            values[name] = values[name] or None
        conn.contract.model_validate(values)
        if conn.contract is MediaConnectionSnapshot:
            require(conn.task_type == row.task_type)
        if conn.protocol == runtime_proto.PROTOCOL:
            require(conn.catalog["kind"] == row.model.model_type)
            require(conn.catalog["input_schema"] == row.input_schema and conn.catalog["defaults"] == row.defaults)
            require(conn.catalog["pricing"] and conn.catalog["prompt_field"] == conn.prompt_field)
    else:
        require(not row.open_image_connection_id and not row.open_media_connection_id)
        if row.model.code == dreamkey.CODE:
            require(row.model.provider.code == "dreamkey" and row.input_schema == dreamkey.input_schema())


def visibility_and_boundaries(rows, media, families):
    """Probe only negative cases. Stop before quote preparation, authorization, holds or job creation."""
    from applications.hidata_backend.hidata_common_backend.src.controller import open_platform_controller
    from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import GenerationRequest
    from applications.hidata_backend.hidata_common_backend.src.service import (
        open_chat_service, open_compat_service, open_platform_service as api, open_runtime_service, seedance_public)

    # Zero isn't a valid ID in model ACLs. No real user, application or credential is accessed.
    # Skip only the thread-scoped DB connection cleanup to preserve this transaction.
    caller = api.Caller(0, UUID(int=0), UUID(int=0))
    models = json.loads(open_platform_controller._model_list.__wrapped__(caller))
    native = {m["id"]: m for m in models["items"]}
    compatible = {m["id"] for m in models["data"]}
    wave = {m["model_id"] for m in open_compat_service.models.__wrapped__(caller, "https://media.invalid")
            if m["compatibility"]["available"]}
    result = {"serialized_items": len(native), "openai_data": len(compatible), "wavespeed_available": len(wave)}
    risks = Counter()
    runtimes = {pk: conn for pk, conn in media.items() if conn.protocol == runtime_proto.PROTOCOL}
    with patch.object(open_runtime_service, "runtime_connection", runtimes.get), \
            patch.object(api.GenerateService, "_quote_prepared_request", lambda **kw: (None, None)):
        for row in rows:
            family = families.get(row.pk)
            if family not in {"media_to_text", "no_media_binding", "non_media_service", "audio_to_text"}:
                continue
            public = seedance_public.model_id(row.public_id)
            group = result.setdefault(family, Counter())
            group["published"] += 1
            group["listed"] += int(public in native)
            group["openai_listed"] += int(public in compatible)
            group["native_declared"] += int(native.get(public, {}).get("protocols", {}).get("native", {}).get("available", False))
            group["wavespeed"] += int(open_compat_service.alias(public) in wave)
            if family == "media_to_text":
                card = runtimes[row.open_media_connection_id].catalog
                fields = {rule["field"] for rule in card["file_inputs"]["roles"]}
                group["only_generic_attachments"] += int(fields == {"attachments"})
            # _publication checks the live ACL even if the model was hidden only from discovery.
            # No order, file or account is created. This does not demonstrate upstream acceptance.
            for chat in (False, True):
                if chat and family not in {"media_to_text", "no_media_binding"}:
                    continue
                route = "chat" if chat else "native"
                params = {}
                if chat:
                    msg = open_chat_service.ChatRequest(model=public, messages=[{"role": "user", "content": "x"}])
                    params = {"messages": msg.messages, "stream": True}
                try:
                    body = GenerationRequest(model=public, prompt="x", parameters=params)
                    api._prepare(caller, body, require_chat=chat)
                except api.OpenError as exc:
                    if exc.status not in (403, 404, 422):
                        raise
                    group[f"{route}_denied_{exc.status}"] += 1
                else:
                    group[f"{route}_without_media_to_quote"] += 1
                    risks[f"{route}_without_media"] += 1
    return result, risks


def inspect_snapshot(cursor):
    from django.db.models import F
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
        OpenModelPublication, OpenModelPublicationVersion)
    from applications.hidata_backend.hidata_common_backend.src.model.open_image_connection_model import OpenImageConnection
    from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import PublicModel
    from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
    from applications.hidata_backend.hidata_common_backend.src.service import (
        open_platform_service as api, open_publications, open_platform_pricing, open_inference_registry,
        open_publication_contract, open_publication_version_service, seedance_public, open_platform_operations)
    from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService

    config = SystemConfig.objects.get(config_key=PricingService.GLOBAL_POLICY_KEY, status=1)
    policy = GlobalPricingPolicySchema.model_validate(config.config_value)
    require(policy.enabled)
    inventory = OpenModelPublication.objects
    rows = list(inventory.filter(enabled=True).select_related("model__provider").defer(
        "model__provider__config", "supplier_sync_state").order_by("id"))
    revisions = {v.publication_id: v for v in OpenModelPublicationVersion.objects.filter(
        publication__enabled=True, version=F("publication__active_version"))}
    media = connectors(OpenMediaConnection, {r.open_media_connection_id for r in rows} - {None}, MediaConnectionSnapshot)
    images = connectors(OpenImageConnection, {r.open_image_connection_id for r in rows} - {None}, ImageConnectionSnapshot)
    eligible = set(open_publications._catalog().values_list("pk", flat=True))
    hidden = set(open_platform_operations.hidden_models())
    names = dict(inventory.values_list("public_id", "pk"))
    cursor.execute("SELECT alias,publication_id FROM hs_mm.model_aliases WHERE enabled")
    aliases = dict(cursor.fetchall())
    cursor.execute("SELECT DISTINCT publication_id,version FROM hs_mm.capabilities WHERE enabled AND sealed")
    capabilities = set(cursor.fetchall())
    counts, families, text_outputs, quotes, protocols, issues = (Counter() for _ in range(6))
    examples, classified = [], {}
    counts.update(enabled=len(rows), disabled=len(names)-len(rows), aliases=len(aliases))
    for alias, pk in aliases.items():
        if any(names[n] != pk for n in seedance_public.aliases(alias) if n in names):
            issues["alias_conflict"] += 1
    for row in rows:
        public = seedance_public.model_id(row.public_id)
        conn = media.get(row.open_media_connection_id) or images.get(row.open_image_connection_id)
        runtime = conn if conn and conn.protocol == runtime_proto.PROTOCOL else None
        stage = "classification"
        try:
            family = classify(row.model.model_type, runtime)
            classified[row.pk] = family
            families[family] += 1
            if row.task_type == "text_to_text":
                text_outputs[family] += 1
            if family in {"non_media_service", "no_media_binding"}:
                counts["excluded"] += 1
                continue
            require(family != "unclassified")
            counts["in_scope"] += 1
            counts["catalog_hidden"] += int(row.public_id in hidden)
            counts["hs_mm_published"] += int((row.pk, row.active_version) in capabilities)
            stage = "catalog_or_alias"
            require(row.pk in eligible and seedance_public.stored_id(public) == row.public_id)
            require(not (row.open_media_connection_id and row.open_image_connection_id))
            require(all(names.get(n, row.pk) == row.pk and aliases.get(n, row.pk) == row.pk
                        for n in seedance_public.aliases(public)))
            require(open_publications.task_compatible(row))
            stage = "active_version"
            rev = revisions[row.pk]
            expected = open_publication_version_service.snapshot(row)
            require(rev.model_id == row.model_id and rev.open_media_connection_id == row.open_media_connection_id
                    and rev.open_image_connection_id == row.open_image_connection_id)
            require(all(k in rev.snapshot and rev.snapshot[k] == v for k, v in expected.items()
                        if k not in {"description", "display_name", "pricing_config"}))
            row._pinned_release = rev.snapshot
            row._pinned_runtime = runtime
            stage = "connector"
            check_connector(conn, row)
            stage = "pricing"
            open_platform_pricing.multiplier(rev.snapshot)
            pricing = PricingService._validate_model_pricing(rev.snapshot["pricing_config"])
            if runtime:
                require(pricing.quote_rule.strategy == pricing.settlement_rule.strategy == "provider_quote")
                require(pricing.currency == "CNY" and pricing.cost_basis == "effective")
            stage = "schema"
            open_publication_contract.validate_input_schema(row.input_schema, row.parameters, row.defaults,
                row.task_type, runtime.parameter_map if runtime else None)
            stage = "public_metadata"
            info = getattr(api, "_customer_info", api._model_info)(row, runtime=runtime)
            PublicModel.model_validate(info).model_dump_json()
            manifest = open_inference_registry.manifest(row, api._model_info(row, runtime=runtime))
            require(manifest["public_id"] == public and manifest["protocols"]["native"]["available"])
            protocols.update(k for k, v in info["protocols"].items() if v["available"])
            counts["metadata_pass"] += 1
            stage = "sample_input"
            example = sample(row, info, runtime, family)
            counts["samples_with_files"] += int(bool(example[2]))
            stage = "quote_or_settlement"
            quotes[exercise_quote(row, runtime, policy, example)] += 1
            counts["passed"] += 1
        except Exception:
            issues[stage] += 1
            counts["blocked"] += 1
            if len(examples) < 25:
                examples.append([stage, hashlib.sha256(public.encode()).hexdigest()[:12]])
    if not counts["in_scope"]:
        issues["no_media"] += 1
    exposure, risks = visibility_and_boundaries(rows, media, classified)
    return dict(counts=counts, families=families, text_to_text=text_outputs, local_quotes=quotes,
                default_acl=exposure, policy_blockers=risks,
                declared_protocols=protocols, issues=issues, examples=examples)


def run():
    from django.db import transaction, connection

    with transaction.atomic(durable=True), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SET LOCAL statement_timeout='5s'")
        cursor.execute("SET LOCAL lock_timeout='1s'")
        cursor.execute("SET LOCAL idle_in_transaction_session_timeout='30s'")
        cursor.execute("SET LOCAL search_path=pg_catalog,hidata_common,pg_temp")
        cursor.execute("""SELECT current_setting('transaction_read_only'),current_database(),
            (SELECT array_agg(version) FROM public.hispeed_schema_version),
            obj_description('hs_mm'::regnamespace, 'pg_namespace')""")
        mode, database, versions, tag = cursor.fetchone()
        require(mode == "on" and database in {"hispeed", "hispeed_clone", "hsmm_lab_django"}
                and versions == [1] and tag == "hispeed-multimodal-v1")
        report = inspect_snapshot(cursor)
        transaction.set_rollback(True)
    return report


def deny_external(event, args):
    # psycopg talks to PostgreSQL via libpq. Block Python HTTP, Redis and other socket clients.
    if event in {"socket.connect", "socket.sendto", "subprocess.Popen", "os.system"}:
        raise RuntimeError("network or subprocess denied")


def main():
    from scripts.runtime import load_environment
    settings = load_environment("backend", docker=True)
    os.environ.clear()
    os.environ.update(settings, PYTHON_DOTENV_DISABLED="1")
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from django.db import connection
    require(connection.vendor == "postgresql" and connection.settings_dict["HOST"] == "postgres")
    connection.settings_dict["OPTIONS"]["options"] += " -c default_transaction_read_only=on"
    try:
        return run()
    finally:
        connection.close()


if __name__ == "__main__":
    sys.addaudithook(deny_external)
    logging.disable(logging.CRITICAL)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = main()
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__, "line": exc.__traceback__.tb_next.tb_lineno}))
        raise SystemExit(2)
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(int(bool(result["issues"] or result["policy_blockers"])))
