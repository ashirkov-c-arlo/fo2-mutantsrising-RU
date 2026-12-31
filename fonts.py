"""Use the game's own bitmap fonts. Supply missing CP1251 letters from the RU patch."""
import struct


NAMES = {f"font{i}.aaf" for i in range(5)} | {"font0.fon"}
KEYS = {prefix + name for prefix in ("", "text/english/", "text/russian/") for name in NAMES}
SAME = dict(zip("АВЕКМНОРСТХаеорсух", "ABEKMHOPCTXaeopcyx"))
LETTERS = "Ёё" + "".join(map(chr, range(ord("А"), ord("я") + 1)))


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


def _write(header, glyphs, aaf):
    table = bytearray(header[:12] if aaf else struct.pack("<I", 256) + header[4:20])
    pixels = bytearray()
    for width, bitmap in glyphs:
        if aaf:
            table.extend(struct.pack(">HHI", width, len(bitmap), len(pixels)))
            pixels.extend(b"".join(bitmap))
        else:
            table.extend(struct.pack("<II", width, len(pixels)))
            for row in bitmap:
                for start in range(0, width, 8):
                    pixels.append(sum(bit << (7 - i) for i, bit in enumerate(row[start:start + 8])))
    return bytes(table + pixels)


def _visible(glyph):
    return any(any(row) for row in glyph[1])


def _fit(glyph, height, source_height):
    width, rows = glyph
    if height == source_height or not rows or not width:
        return glyph
    # AAF glyphs sit on the bottom of the line. Keep the same baseline after scaling.
    target = max(1, round(len(rows) * height / source_height))
    return width, [rows[int((y + 0.5) * len(rows) / target)] for y in range(target)]


def localized_font(master, name, template):
    aaf = name.endswith(".aaf")
    base = master.get("text/english/" + name) or master.get(name)
    if not base:
        raise ValueError("font not found")
    height, original = _read(base, aaf)
    # A Western font can have 256 glyphs too. Check for matching Cyrillic shapes.
    if (len(original) == 256
            and all(original[c.encode("cp1251")[0]] == original[ord(SAME[c])] for c in "АЕНОРС")
            and all(_visible(original[n]) for n in LETTERS.encode("cp1251"))):
        return base
    russian = master.get("text/russian/" + name)
    source_height, fallback = _read(russian or template, aaf)
    if len(fallback) != 256 or not all(_visible(fallback[n]) for n in LETTERS.encode("cp1251")):
        raise ValueError("CP1251")
    merged = original + [_fit(g, height, source_height) for g in fallback[len(original):]]
    for letter in LETTERS + "№«»—–„“”°™":
        code = letter.encode("cp1251")[0]
        if letter not in LETTERS and letter != "№" and _visible(merged[code]):
            continue
        merged[code] = _fit(fallback[code], height, source_height)
        if not russian and letter in SAME:
            glyph = original[ord(SAME[letter])]
            if _visible(glyph):
                merged[code] = glyph
        if not russian and letter in "ИЯ":
            glyph = original[ord("N" if letter == "И" else "R")]
            if _visible(glyph):
                merged[code] = glyph[0], [row[::-1] for row in glyph[1]]
    return _write(base, merged, aaf)
