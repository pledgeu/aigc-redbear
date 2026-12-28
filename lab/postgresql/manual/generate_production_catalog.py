"""Render additive develop-schema catalog SQL offline; never connects to a database."""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def load_constants(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def literal(value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return "'" + value.replace("'", "''") + "'"


def render():
    registry = yaml.safe_load((ROOT / "applications/hidata_aiend/src/configs/model.yaml").read_text())
    configs = ROOT / "applications/hidata_backend/hidata_common_backend/src/config"
    prices = load_constants(configs / "runtime_model_pricing.py").RUNTIME_MODEL_PRICING_CONFIGS
    capabilities = load_constants(configs / "model_capabilities.py").MODEL_CAPABILITIES
    rows = []
    providers = set()
    for kind, handlers in registry["models"].items():
        defaults = dict(registry.get("defaults", {}).get(kind, {}))
        candidates = {}
        for provider, models in handlers.items():
            for code in models:
                candidates.setdefault(code, []).append(provider)
        for code, providers_for_code in candidates.items():
            if code not in defaults and len(providers_for_code) == 1:
                defaults[code] = providers_for_code[0]
        for code, provider in sorted(defaults.items()):
            if kind not in {"text", "image", "video", "audio"}:
                continue
            if code not in registry["models"].get(kind, {}).get(provider, {}):
                raise ValueError(f"Registry default missing implementation: {provider}/{code}")
            providers.add(provider)
            capability = capabilities.get(code, {})
            modes = " ".join(capability.get("modes") or [])
            inputs = ["text"]
            if capability.get("max_reference_images", 0) or "image-edit" in code or code in {"kimi-k3", "kimi-k3.1-pro", "doubao-seed-2-1-pro"}:
                inputs.append("image")
            if capability.get("max_reference_videos", 0):
                inputs.append("video")
            if capability.get("max_reference_audios", 0):
                inputs.append("audio")
            if code.startswith("ws-image-"):
                inputs = ["image"]
            if code == "video-subtitle-erase":
                inputs = ["video", "image"]
            name = "WaveSpeed Image Upscaler" if code == "ws-image-upscale" else code
            rows.append("  (" + ",".join(literal(v) for v in (provider, code, name, kind, inputs, [kind], prices.get(code, {}))) + ")")
    provider_values = ",\n".join("  (" + literal(provider) + ")" for provider in sorted(providers))
    return """-- Generated offline from the merged provider registry and production bootstrap price constants.
-- Adds missing records only. Every inserted provider/model is DISABLED pending configuration.
-- No existing prices, provider bindings, status, parameters or credentials are modified.
BEGIN;
CREATE TEMP TABLE production_catalog_bootstrap (
  provider text, code text, name text, kind text, inputs jsonb, outputs jsonb, pricing jsonb
) ON COMMIT DROP;
INSERT INTO production_catalog_bootstrap VALUES
""" + ",\n".join(rows) + ";\n" + """
INSERT INTO hidata_ai.ai_providers(code,name,provider_type,config,status,created_at,updated_at)
SELECT v.code,v.code,v.code,'{}'::jsonb,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP
FROM (VALUES
""" + provider_values + """
) v(code)
ON CONFLICT (code) DO NOTHING;

INSERT INTO hidata_ai.ai_models
(provider_id,code,name,model_type,input_types,output_types,default_params,pricing_config,status,created_at,updated_at)
SELECT p.id,v.code,v.name,v.kind,v.inputs,v.outputs,'{}'::jsonb,v.pricing,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP
FROM production_catalog_bootstrap v JOIN hidata_ai.ai_providers p ON p.code=v.provider
ON CONFLICT (code) DO NOTHING;

-- Report conflicting existing provider bindings and unpriced/disabled entries for admin review.
SELECT v.code, v.provider AS registry_provider, p.code AS database_provider,
       m.status, m.pricing_config,
       (p.code IS DISTINCT FROM v.provider) AS provider_conflict
FROM production_catalog_bootstrap v
JOIN hidata_ai.ai_models m ON m.code=v.code
LEFT JOIN hidata_ai.ai_providers p ON p.id=m.provider_id
WHERE p.code IS DISTINCT FROM v.provider OR m.status<>1 OR COALESCE(m.pricing_config,'{}'::jsonb)='{}'::jsonb
ORDER BY v.code;
COMMIT;
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(render(), encoding="utf-8")
