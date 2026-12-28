"""FullCup account capabilities verified with /available-models on 2026-11-21.

Keys are task identities; model IDs are configured in model.yaml.
Reference-only models must not silently reinterpret first/last frames.
"""

RATIOS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")


def spec(resolutions, *, images=9, videos=0, audios=3, frames=False,
         text=True, image_required=False, durations=range(4, 16), ratios=RATIOS,
         prompt_limit=5000):
    return dict(resolutions={v.lower(): v for v in resolutions}, images=images,
                videos=videos, audios=audios, frames=frames, text=text,
                image_required=image_required, durations=tuple(durations),
                ratios=ratios, prompt_limit=prompt_limit)


MODELS = {
    "jinchuan-seedance-2-0": spec(["480P", "720P", "1080P", "4K"], frames=True, videos=3),
    "jinchuan-seedance-2-0-fast": spec(["480P", "720P"], videos=3, text=False, image_required=True),
    "jinchuan-seedance-2-0-mini": spec(["480P", "720P"], videos=3, text=False),
    "jinchuan-wan-3-0": spec(["480P", "720P"], images=10, videos=5, audios=5, durations=(5, 10, 15, 30)),
    "jinchuan-kling-4": spec(["720P", "1080p", "4k"], images=10, videos=1, audios=0, frames=True, durations=range(3, 31), prompt_limit=15000),
    "jinchuan-minimax-h3": spec(["768p"], ratios=("16:9", "9:16", "1:1"), prompt_limit=15000),
    "jinchuan-seedance-2-5": spec(["480P", "720P", "1080P"], images=30, videos=10,
                                 audios=10, frames=True, durations=range(4, 31), prompt_limit=15000),
}
