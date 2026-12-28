"""Time Chinese ad captions to words heard in the audible voice tracks."""

import os
from functools import lru_cache

import numpy as np


@lru_cache(maxsize=1)
def _recognizer():
    from faster_whisper import WhisperModel
    from faster_whisper.feature_extractor import FeatureExtractor

    model = os.environ.get("HIDATA_AD_SPEECH_MODEL") or "large-v3-turbo"
    try:
        recognizer = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)
    except FileNotFoundError:
        recognizer = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4)
    # Older cached checkpoints may omit the optional preprocessor config.
    if recognizer.feat_kwargs.get("feature_size", 80) != recognizer.model.n_mels:
        recognizer.feature_extractor = FeatureExtractor(**{**recognizer.feat_kwargs, "feature_size": recognizer.model.n_mels})
    return recognizer


def speech_captions(pcm_path, duration, vocabulary):
    from opencc import OpenCC

    audio = np.memmap(pcm_path, dtype="<f4", mode="r")
    segments, _ = _recognizer().transcribe(
        audio, language="zh", vad_filter=True, word_timestamps=True, condition_on_previous_text=False,
        hotwords=vocabulary[:300],
        vad_parameters={"min_silence_duration_ms": 350},
    )
    converter = OpenCC("t2s")
    cues = []
    for segment in segments:
        cue = None
        for word in segment.words or ():
            start = max(cues[-1]["end"] if cues else 0, float(word.start))
            end = min(float(word.end), duration)
            if start >= duration or not word.word.strip():
                continue
            text = converter.convert(word.word)
            if end <= start and cues:
                cues[-1]["text"] += text
                continue
            if (cue is None or start - cue["end"] > .35 or len(cue["text"]) + len(text) > 20
                    or cue["text"].rstrip().endswith(("。", "！", "？", "，", "；", "!", "?"))):
                cue = {"text": text.lstrip(), "start": start, "end": end}
                cues.append(cue)
            else:
                cue["text"] += text
                cue["end"] = end
    return [cue for cue in cues if cue["end"] > cue["start"]]
