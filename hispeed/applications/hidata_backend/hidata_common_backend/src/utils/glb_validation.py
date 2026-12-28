"""Bounds for self-contained glTF 2 binary assets used by the director studio."""
import json
import struct

MAX_GLB_BYTES = 20 * 1024 * 1024


def validate_glb(data: bytes) -> dict:
    if len(data) < 20 or len(data) > MAX_GLB_BYTES:
        raise ValueError("GLB 文件为空、损坏或超过 20 MB")
    magic, version, length = struct.unpack_from("<III", data)
    if magic != 0x46546C67 or version != 2 or length != len(data):
        raise ValueError("请选择有效的 glTF 2.0 二进制 GLB 文件")
    cursor, chunks = 12, []
    while cursor < length:
        if cursor + 8 > length:
            raise ValueError("GLB 数据块不完整")
        size, kind = struct.unpack_from("<II", data, cursor)
        cursor += 8
        if size % 4 or cursor + size > length:
            raise ValueError("GLB 数据块长度不正确")
        chunks.append((kind, cursor, size))
        cursor += size
    if not chunks or chunks[0][0] != 0x4E4F534A or chunks[0][2] > 2 * 1024 * 1024:
        raise ValueError("GLB 缺少有效的场景描述")
    if len(chunks) > 2 or (len(chunks) == 2 and chunks[1][0] != 0x004E4942):
        raise ValueError("GLB 包含不支持的数据块")
    _, offset, size = chunks[0]
    try:
        document = json.loads(data[offset:offset + size].decode("utf-8"))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("GLB 场景描述损坏") from exc
    if not isinstance(document, dict) or not isinstance(document.get("asset"), dict) or document["asset"].get("version") != "2.0":
        raise ValueError("仅支持 glTF 2.0 模型")
    pending = [(document, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 64:
            raise ValueError("模型层级过深")
        if isinstance(value, dict):
            if "uri" in value:
                raise ValueError("请导出纹理和缓冲区内嵌的 GLB，不支持外部资源")
            pending.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            pending.extend((item, depth + 1) for item in value)
    return document


def read_model_bytes(body, expected_size: int) -> bytes:
    """Read a bounded SDK body and close it on success or failure."""
    content = bytearray()
    try:
        if not 0 < expected_size <= MAX_GLB_BYTES:
            raise ValueError("模型大小不可用")
        for chunk in body.iter_bytes():
            if len(content) + len(chunk) > expected_size:
                raise ValueError("模型内容大小不一致")
            content.extend(chunk)
        if len(content) != expected_size:
            raise ValueError("模型内容不完整")
        return bytes(content)
    finally:
        body.close()
