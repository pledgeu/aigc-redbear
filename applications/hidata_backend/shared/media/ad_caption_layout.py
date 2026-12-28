"""Keep the approved script and the local timing of its sentences together."""
from bisect import bisect_right
import re


def sentence_ranges(text, shot_ends=()):
    # Keep punctuation with the words before it, including closing quotation marks.
    breaks = [m.end() for m in re.finditer(r'(?:[，。！？；!?;\n]+|(?<!\d)[.,]+|[.,]+(?!\d))[”’」』"]*', text)]
    breaks = sorted(set(breaks).union(end for end in shot_ends if 0 < end < len(text)))
    starts = [0, *breaks]
    return [(a, b) for a, b in zip(starts, [*breaks, len(text)]) if b > a]


def timed_sentences(text, anchors, shot_ends=()):
    offsets = [p for p, _ in anchors]

    def time_at(offset):
        if offset >= len(text):
            return anchors[-1][1]
        i = bisect_right(offsets, offset) - 1
        a, begin = anchors[i]
        b, end = anchors[i + 1]
        return begin + (end - begin) * (offset - a) / (b - a)

    return [dict(text=text[a:b], start=time_at(a), end=time_at(b)) for a, b in sentence_ranges(text, shot_ends)]
