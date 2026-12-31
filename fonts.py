"""Build and check the Mojave CP1251 bitmap fonts for Fallout 2."""
from pathlib import Path
import struct


NAMES = {f"font{i}.aaf" for i in range(5)} | {"font0.fon"}
TARGETS = {prefix + name for prefix in ("mods/mr/", "mods/mr/text/english/") for name in NAMES}
REQUIRED = set(range(33, 256)) - {127, 160}
ROOT = Path(__file__).resolve().parent


def _read(data, aaf):
    if aaf:
        magic, height, gap, space, lead = struct.unpack_from(">4s4H", data)
        if magic != b"AAFF" or max(gap, space, lead) > 64:
            raise ValueError("AAFF")
        count, header = 256, 12
    else:
        count, height, gap = struct.unpack_from("<III", data)
        if not 127 <= count <= 256 or gap > 64:
            raise ValueError("FON")
        header = 20
    if not 1 <= height <= 64:
        raise ValueError("font height")
    pixels = memoryview(data)[header + count * 8:]
    glyphs = []
    for i in range(count):
        pos = header + 8 * i
        if aaf:
            width, rows, offset = struct.unpack_from(">HHI", data, pos)
            stride = width
        else:
            width, offset = struct.unpack_from("<II", data, pos)
            rows, stride = height, (width + 7) // 8
        if width > 64 or rows > height or offset + rows * stride > len(pixels):
            raise ValueError("font glyph")
        bitmap = []
        for y in range(rows):
            start = offset + y * stride
            row = pixels[start:start + stride]
            if aaf:
                if max(row, default=0) > 13:
                    raise ValueError("AAF intensity")
                bitmap.append(bytes(row))
            else:
                bitmap.append(bytes((row[x // 8] >> (7 - x % 8)) & 1 for x in range(width)))
        glyphs.append((width, bitmap))
    return height, glyphs


def _complete(glyphs):
    return len(glyphs) == 256 and all(any(map(any, glyphs[i][1])) for i in REQUIRED)


def _design():
    ink = {".": 0, "-": 2, "+": 4, "o": 6, "#": 7}
    glyphs = {}
    for line in (ROOT / "mojave.txt").read_text("utf-8").splitlines():
        if not line or line.startswith("//"):
            continue
        chars, offset, *pattern = line.split()
        if offset not in ("0", "1") or not 1 <= len(pattern) <= 8 + int(offset):
            raise ValueError(f"Glyph height: {chars}")
        bottom = 8 + int(offset)
        width = len(pattern[0])
        if not 1 <= width <= 8 or any(len(row) != width for row in pattern):
            raise ValueError(f"Glyph width: {chars}")
        rows = [bytes(width)] * 9
        rows[bottom - len(pattern):bottom] = [bytes(ink[c] for c in row) for row in pattern]
        for code in chars.encode("cp1251"):
            if code in glyphs:
                raise ValueError(f"Duplicate glyph: {chars}")
            glyphs[code] = rows
    glyphs[0x98] = glyphs[ord("?")]  # CP1251 does not define 0x98.
    blank = [bytes(2)] * 9
    return [glyphs[i] if i in REQUIRED else blank for i in range(256)]


def _scale(values, length):
    # Use the nearest pixel to keep the one-pixel gaps in small letters.
    return bytes(values[int((i + 0.5) * len(values) / length)] for i in range(length))


def _resize(rows, height):
    if height == 9:
        return rows
    # Scale accents, capitals, lowercase and descenders separately to keep a common baseline.
    accent, upper, lower, tail = {11: (1, 2, 6, 2), 12: (1, 2, 7, 2), 16: (2, 3, 8, 3)}[height]
    width = round(len(rows[0]) * {11: 1, 12: 1.16, 16: 1.4}[height])
    columns = []
    for col in zip(*rows):
        columns.append(_scale(col[:1], accent) + _scale(col[1:3], upper)
                       + _scale(col[3:8], lower) + _scale(col[8:], tail))
    return [_scale(row, width) for row in zip(*columns)]


def _encode(design, height, aaf):
    if aaf:
        header = struct.pack(">4s4H", b"AAFF", height, 1, 2 if height == 9 else 3, int(height != 9))
    else:
        header = struct.pack("<5I", 256, height, 1, 0, 0)
    table, pixels = bytearray(header), bytearray()
    for glyph in design:
        rows = _resize(glyph, height)
        width = len(rows[0])
        if aaf:
            table.extend(struct.pack(">HHI", width, height, len(pixels)))
            pixels.extend(b"".join(rows))
        else:
            table.extend(struct.pack("<II", width, len(pixels)))
            for row in rows:
                pixels.append(sum(1 << (7 - x) for x, value in enumerate(row) if value >= 4))
    return bytes(table + pixels)


def build():
    design = _design()
    files = {f"font{i}.aaf": _encode(design, height, True)
             for i, height in enumerate((11, 9, 16, 12, 16))}
    files["font0.fon"] = _encode(design, 9, False)
    for name, data in files.items():
        _, glyphs = _read(data, name.endswith(".aaf"))
        if not _complete(glyphs):
            raise ValueError(f"Missing glyphs in {name}")
    return files


if __name__ == "__main__":
    files = build()
    for name in sorted(TARGETS):
        (ROOT / "patch/new" / name).write_bytes(files[Path(name).name])
