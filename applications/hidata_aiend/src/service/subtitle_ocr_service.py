"""CPU OCR worker. Run in a bounded subprocess, never unwarp video frames."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image


def recognize_directory(directory: Path) -> list[dict]:
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
    frames = []
    for path in sorted(directory.glob("*.jpg")):
        with Image.open(path) as image:
            width, height = image.size
        raw, _ = engine(str(path), use_cls=False)
        blocks = []
        for polygon, text, confidence in raw or []:
            if not text.strip() or float(confidence) < 0.65:
                continue
            xs, ys = [float(p[0]) for p in polygon], [float(p[1]) for p in polygon]
            blocks.append(
                {
                    "text": text,
                    "confidence": float(confidence),
                    "bbox": [
                        min(xs) / width,
                        min(ys) / height,
                        max(xs) / width,
                        max(ys) / height,
                    ],
                }
            )
        frames.append({"file": path.name, "blocks": blocks})
    return frames


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(
        json.dumps(recognize_directory(Path(sys.argv[1])), ensure_ascii=False)
    )
