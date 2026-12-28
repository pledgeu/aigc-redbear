"""One paid local APIYI image smoke test; never retries the generation POST.

Example: python -m scripts.test_apiyi_image_edit --reference-url HTTPS_URL
Use APIYI_REFERENCE_HOSTS for explicitly trusted storage when using proxy DNS.
"""
import argparse
import base64
import io
import json
import time
from pathlib import Path

from PIL import Image

from applications.hidata_aiend.src.factory.image_factory import image_factory
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-url", action="append", default=[])
    parser.add_argument("--model", default="gpt-image-2-image-edit")
    parser.add_argument("--output")
    parser.add_argument("--format", choices=["png", "gif"], default="png")
    parser.add_argument("--size", default="1k")
    parser.add_argument("--ratio", default="1:1")
    parser.add_argument("--quality", choices=["low", "medium", "high", "auto"], default="low")
    parser.add_argument("--prompt", default="Preserve the exact logo and lettering in the reference image. Change only the white background to pale lavender. Do not add any new objects or text.")
    args = parser.parse_args()
    output = Path(args.output or f"/tmp/hidata-apiyi-image-edit.{args.format}")
    if args.model.endswith("-image-edit") != bool(args.reference_url):
        parser.error("图生图需提供--reference-url；文生图不能携带参考图")
    handler, context = image_factory.get_model("apiyi/" + args.model)
    request = ImageGenerateRequest(model="apiyi/" + args.model, prompt=args.prompt,
        output_format=args.format, images=args.reference_url, size=args.size, ratio=args.ratio,
        quality=args.quality if args.model.startswith("gpt-image-") else None)
    started = time.monotonic()
    print(json.dumps({"stage": "submitting", "provider": context.provider_code,
                      "model": context.model_id}), flush=True)
    try:
        result = handler.generate(request, context)
        raw = base64.b64decode(result.images[0]["b64_json"], validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            dimensions = image.size
            frames = image.n_frames
            if image.format.lower() != args.format or (args.format == "gif" and frames < 2):
                raise ValueError("Unexpected output format or frame count")
        cover_path = None
        if args.format == "gif":
            if len(result.images) != 2 or result.images[1].get("sticker_role") != "cover":
                raise ValueError("Missing sticker cover")
            cover = base64.b64decode(result.images[1]["b64_json"], validate=True)
            with Image.open(io.BytesIO(cover)) as still:
                if still.format != "PNG" or still.size != dimensions:
                    raise ValueError("Unexpected sticker cover format or dimensions")
            cover_path = output.with_name(output.stem + "-cover.png")
            cover_path.write_bytes(cover)
        output.write_bytes(raw)
        print(json.dumps({"result": "PASS", "seconds": round(time.monotonic()-started, 2),
                          "dimensions": dimensions, "frames": frames, "output": str(output),
                          "cover": str(cover_path) if cover_path is not None else None,
                          "usage": result.usage,
                          "timings": (result.provider_metadata or {}).get("timings")}, ensure_ascii=False))
    except Exception as exc:
        # No raw upstream bodies, prompts, signed reference URLs or credentials.
        print(json.dumps({"result": "FAIL", "error_type": type(exc).__name__,
                          "status": getattr(exc, "status_code", None),
                          "provider_error": getattr(exc, "provider_error", None)}))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
