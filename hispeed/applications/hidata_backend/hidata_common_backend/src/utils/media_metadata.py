from __future__ import annotations

import struct
from typing import BinaryIO


def extract_mp4_duration(stream: BinaryIO) -> float | None:
    """Read the MP4/MOV movie-header duration without decoding media frames."""
    original_position = stream.tell()
    try:
        stream.seek(0, 2)
        file_size = stream.tell()
        return _find_duration(stream, 0, file_size)
    except (OSError, ValueError, struct.error):
        return None
    finally:
        stream.seek(original_position)


def _find_duration(stream: BinaryIO, start: int, end: int) -> float | None:
    position = start
    while position + 8 <= end:
        stream.seek(position)
        header = stream.read(8)
        if len(header) != 8:
            return None

        box_size, box_type = struct.unpack(">I4s", header)
        header_size = 8
        if box_size == 1:
            extended_size = stream.read(8)
            if len(extended_size) != 8:
                return None
            box_size = struct.unpack(">Q", extended_size)[0]
            header_size = 16
        elif box_size == 0:
            box_size = end - position

        if box_size < header_size or position + box_size > end:
            return None

        payload_start = position + header_size
        payload_end = position + box_size
        if box_type == b"mvhd":
            return _read_movie_header_duration(stream, payload_start, payload_end)
        if box_type == b"moov":
            duration = _find_duration(stream, payload_start, payload_end)
            if duration is not None:
                return duration
        position = payload_end

    return None


def _read_movie_header_duration(
    stream: BinaryIO, payload_start: int, payload_end: int
) -> float | None:
    stream.seek(payload_start)
    version_flags = stream.read(4)
    if len(version_flags) != 4:
        return None

    version = version_flags[0]
    if version == 0:
        values = stream.read(16)
        if len(values) != 16 or stream.tell() > payload_end:
            return None
        _, _, timescale, duration = struct.unpack(">IIII", values)
    elif version == 1:
        values = stream.read(28)
        if len(values) != 28 or stream.tell() > payload_end:
            return None
        _, _, timescale, duration = struct.unpack(">QQIQ", values)
    else:
        return None

    if timescale <= 0 or duration <= 0:
        return None
    return duration / timescale
