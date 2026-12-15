"""Read only the GGUF header. The tensor data is never loaded."""
import hashlib
import struct
from pathlib import Path

HEADER_LIMIT = 1_048_576
_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}


def inspect(path):
    file = Path(path)
    if file.is_symlink() or not file.is_file() or file.suffix.casefold() != ".gguf":
        raise ValueError("GGUF 파일만 등록할 수 있습니다.")
    size = file.stat().st_size
    if not 32 <= size <= 20 * 1024 ** 3:
        raise ValueError("GGUF 파일 크기를 확인하세요.")
    with file.open("rb") as handle:
        blob = handle.read(HEADER_LIMIT)
    if not blob.startswith(b"GGUF"):
        raise ValueError("GGUF 헤더가 아닙니다.")
    version, tensors, pairs = struct.unpack_from("<IQQ", blob, 4)
    if not 2 <= version <= 4 or tensors < 0 or not 0 <= pairs <= 10_000:
        raise ValueError("지원하지 않는 GGUF 버전입니다.")
    offset = 24
    found = {}
    for _ in range(pairs):
        if offset >= len(blob):
            break
        key, offset = _string(blob, offset)
        if offset + 4 > len(blob):
            raise ValueError("GGUF 헤더가 잘렸습니다.")
        kind = struct.unpack_from("<I", blob, offset)[0]
        offset += 4
        if kind == 8 and key in {"general.architecture", "general.name"}:
            value, offset = _string(blob, offset)
            found[key] = value
            # Tokenizer arrays in Gemma can exceed the bounded header preview.
            if len(found) == 2:
                break
        else:
            offset = _skip(blob, offset, kind)
    prefix = hashlib.sha256(blob).hexdigest()
    return {"architecture": found.get("general.architecture", ""), "name": found.get("general.name", ""),
            "bytes": size, "prefix_sha256": prefix, "header_complete": size <= len(blob)}


def _string(blob, offset):
    if offset + 8 > len(blob):
        raise ValueError("GGUF 헤더가 잘렸습니다.")
    length = struct.unpack_from("<Q", blob, offset)[0]
    if length > 100_000 or offset + 8 + length > len(blob):
        raise ValueError("GGUF 헤더가 잘렸습니다.")
    start = offset + 8
    return blob[start:start + length].decode("utf-8", "replace"), start + length


def _skip(blob, offset, kind):
    if kind in _SIZES:
        step = _SIZES[kind]
        if offset + step > len(blob):
            raise ValueError("GGUF 헤더가 잘렸습니다.")
        return offset + step
    if kind == 8:
        _, offset = _string(blob, offset)
        return offset
    if kind == 9:
        if offset + 12 > len(blob):
            raise ValueError("GGUF 헤더가 잘렸습니다.")
        element, count = struct.unpack_from("<IQ", blob, offset)
        offset += 12
        if count > 100_000:
            raise ValueError("GGUF 배열이 너무 큽니다.")
        for _ in range(count):
            offset = _skip(blob, offset, element)
        return offset
    raise ValueError("알 수 없는 GGUF 값입니다.")
