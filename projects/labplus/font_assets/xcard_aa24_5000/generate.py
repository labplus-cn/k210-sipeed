"""Generate the XCard 24x24, 4-bit grayscale subset font (XGF1)."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parent
HEADER = struct.Struct("<4sBBBBHHI")
ENTRY = struct.Struct("<HBB")
CELL = 24
SAMPLES = 4
GLYPH_BYTES = CELL * CELL // 2


def cmap_has(font_path, points):
    """Check the font's Unicode cmap, so missing glyphs cannot become tofu."""
    data = font_path.read_bytes()
    tables = struct.unpack_from(">H", data, 4)[0]
    cmap = None
    for i in range(tables):
        tag, _, offset, length = struct.unpack_from(">4sIII", data, 12 + i * 16)
        if tag == b"cmap":
            cmap = offset
            break
    if cmap is None:
        raise ValueError("Font has no cmap")
    count = struct.unpack_from(">H", data, cmap + 2)[0]
    candidates = []
    for i in range(count):
        platform, encoding, offset = struct.unpack_from(">HHI", data, cmap + 4 + 8 * i)
        pos = cmap + offset
        fmt = struct.unpack_from(">H", data, pos)[0]
        if (platform == 0 or (platform == 3 and encoding in (1, 10))) and fmt in (4, 12):
            candidates.append((fmt, pos))

    def has(pos, fmt, cp):
        if fmt == 12:
            groups = struct.unpack_from(">I", data, pos + 12)[0]
            for j in range(groups):
                first, last, glyph = struct.unpack_from(">III", data, pos + 16 + 12 * j)
                if first <= cp <= last:
                    return glyph + cp - first != 0
            return False
        if cp > 0xffff:
            return False
        n = struct.unpack_from(">H", data, pos + 6)[0] // 2
        ends = pos + 14
        starts = ends + 2 * n + 2
        deltas = starts + 2 * n
        ranges = deltas + 2 * n
        for j in range(n):
            end = struct.unpack_from(">H", data, ends + 2 * j)[0]
            start = struct.unpack_from(">H", data, starts + 2 * j)[0]
            if start <= cp <= end:
                delta = struct.unpack_from(">h", data, deltas + 2 * j)[0]
                ro = struct.unpack_from(">H", data, ranges + 2 * j)[0]
                if not ro:
                    return (cp + delta) & 0xffff != 0
                glyph = struct.unpack_from(">H", data, ranges + 2 * j + ro + 2 * (cp - start))[0]
                return glyph != 0 and (glyph + delta) & 0xffff != 0
        return False

    if not candidates:
        raise ValueError("Font has no supported Unicode cmap")
    return [cp for cp in points if not any(has(pos, fmt, cp) for fmt, pos in candidates)]


def load_font(path, size):
    font = ImageFont.truetype(str(path), size * SAMPLES)
    font.set_variation_by_axes([500])
    return font


def choose_font(path, chars):
    # Use a common CJK baseline. Adjust rare Latin descenders only if needed
    # to keep all ink inside the cell.
    for size in range(CELL - 2, 17, -1):
        font = load_font(path, size)
        boxes = [font.getbbox(c, anchor="ls") for c in chars]
        left = min(b[0] for b in boxes)
        right = max(max(b[2], font.getlength(c)) for c, b in zip(chars, boxes))
        cjk = [font.getbbox(c, anchor="ls") for c in chars if ord(c) > 127]
        top = min(b[1] for b in cjk)
        bottom = max(b[3] for b in cjk)
        if bottom - top <= (CELL - 2) * SAMPLES and left >= -2 * SAMPLES and right <= (CELL - 2) * SAMPLES:
            baseline = (CELL * SAMPLES - (bottom - top)) // 2 - top
            return font, size, baseline
    raise ValueError("Glyphs do not fit in the cell")

def encode_glyph(font, c, baseline):
    side = CELL * SAMPLES
    box = font.getbbox(c, anchor="ls")
    # Some Latin symbols (notably '|') extend beyond the CJK cell.
    # Fit those glyphs individually before rasterizing to avoid clipping.
    size = font.size
    while box[3] - box[1] > side - 2 * SAMPLES:
        size -= 1
        if size <= 0:
            raise ValueError("Glyph does not fit in the cell")
        font = font.font_variant(size=size)
        font.set_variation_by_axes([500])
        box = font.getbbox(c, anchor="ls")
    im = Image.new("L", (side, side), 0)
    baseline = max(SAMPLES - box[1], min(baseline, side - SAMPLES - box[3]))
    ImageDraw.Draw(im).text((2 * SAMPLES, baseline), c, font=font, fill=255, anchor="ls")
    im = im.resize((CELL, CELL), Image.Resampling.LANCZOS)
    pixels = im.tobytes()
    levels = [(p * 15 + 127) // 255 for p in pixels]
    packed = bytes((levels[i] << 4) | levels[i + 1] for i in range(0, len(levels), 2))
    advance = min(CELL, max(1, math.ceil(max(font.getlength(c), box[2]) / SAMPLES) + 2))
    return advance, packed


def decode_glyph(blob):
    pixels = []
    for b in blob:
        pixels.extend(((b >> 4) * 17, (b & 15) * 17))
    return Image.frombytes("L", (CELL, CELL), bytes(pixels))


def preview(binary, output):
    magic, w, h, bpp, flags, count, entry_size, offset = HEADER.unpack_from(binary)
    assert (magic, w, h, bpp, flags, entry_size) == (b"XGF1", CELL, CELL, 4, 0, 4)
    glyphs = {}
    for i in range(count):
        cp, advance, reserved = ENTRY.unpack_from(binary, HEADER.size + i * entry_size)
        start = offset + i * GLYPH_BYTES
        glyphs[chr(cp)] = (advance, decode_glyph(binary[start:start + GLYPH_BYTES]))

    def draw_line(canvas, text, x, y):
        mask = Image.new("L", canvas.size, 0)
        for c in text:
            advance, alpha = glyphs[c]
            mask.paste(alpha, (x, y))
            x += advance
        edge = mask.filter(ImageFilter.MaxFilter(3))
        canvas.paste((0, 0, 0), (0, 0), edge)
        canvas.paste((255, 255, 255), (0, 0), mask)
    canvas = Image.new("RGB", (640, 240))
    for x, bg in ((0, (45, 48, 52)), (320, (220, 220, 220))):
        panel = Image.new("RGB", (320, 240), bg)
        for y, text in ((8, "识别数字：5"), (48, "概率：98.5%"),
                        (88, "已标注 赵华"), (128, "按S1键添加人脸数据"),
                        (168, "蓝色 结果12"), (208, "In download mode.")):
            draw_line(panel, text, 2, y)
        canvas.paste(panel, (x, 0))
    canvas.save(output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--font", required=True, type=Path, help="Noto Sans SC variable TTF")
    args = parser.parse_args()
    phrases = (ROOT / "phrases.txt").read_text(encoding="utf-8")
    # Preserve the linked list and all characters from the previous font.
    source = "".join((ROOT / "common_5000.txt").read_text(encoding="utf-8-sig").split())
    previous = (ROOT / "common_2500.txt").read_text(encoding="utf-8").strip()
    if len(source) != 4845 or len(set(source)) != 4845:
        raise ValueError("Unexpected linked character list")
    if len(previous) != 2500 or len(set(previous)) != 2500:
        raise ValueError("Unexpected previous character list")
    common = set(source) | set(previous)
    # Printable ASCII supports dynamic numbers and protocol labels.
    chars = sorted(set(chr(i) for i in range(32, 127)) |
                   set(c for c in phrases if ord(c) > 127) | set(common))
    if any(ord(c) > 0xffff for c in chars):
        raise ValueError("XGF1 supports BMP code points only")
    missing = cmap_has(args.font, [ord(c) for c in chars])
    if missing:
        raise ValueError("Missing glyphs: " + " ".join("U+%04X" % cp for cp in missing))
    font, size, baseline = choose_font(args.font, chars)
    index, payload = bytearray(), bytearray()
    for c in chars:
        advance, bitmap = encode_glyph(font, c, baseline)
        index.extend(ENTRY.pack(ord(c), advance, 0))
        payload.extend(bitmap)
    offset = HEADER.size + len(index)
    binary = HEADER.pack(b"XGF1", CELL, CELL, 4, 0, len(chars), ENTRY.size, offset) + index + payload
    (ROOT / "xcard_aa24_5000.bin").write_bytes(binary)
    (ROOT / "characters.txt").write_text("".join(chars) + "\n", encoding="utf-8")
    (ROOT / "build.json").write_text(json.dumps({
        "format": "XGF1", "glyph_count": len(chars), "bytes": len(binary),
        "cell": [CELL, CELL], "bits_per_pixel": 4, "font_size_px": size,
        "weight": 500, "common_han_count": len(common), "linked_character_count": len(source), "character_list_sha256": hashlib.sha256((ROOT / "common_5000.txt").read_bytes()).hexdigest(), "source_sha256": hashlib.sha256(args.font.read_bytes()).hexdigest(),
        "sha256": hashlib.sha256(binary).hexdigest()
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    preview(binary, ROOT / "preview.png")
    print("Generated", len(chars), "glyphs,", len(binary), "bytes")


if __name__ == "__main__":
    main()
