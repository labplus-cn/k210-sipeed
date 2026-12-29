"""XGF1 4-bit grayscale font renderer for the XCard RGB565 framebuffer."""
import flash
import ustruct


def _blend_table(color):
    # Separate 5/6/5-bit channel tables for 16 coverage levels.
    r, g, b = color[0] >> 3, color[1] >> 2, color[2] >> 3
    table = bytearray(16 * 128)
    for alpha in range(16):
        base = alpha * 128
        for value in range(32):
            table[base + value] = (value * (15 - alpha) + r * alpha + 7) // 15
            table[base + 96 + value] = (value * (15 - alpha) + b * alpha + 7) // 15
        for value in range(64):
            table[base + 32 + value] = (value * (15 - alpha) + g * alpha + 7) // 15
    return table


def _blend_pixel(pixel, alpha, table):
    # The Maix image RGB565 word has red in bits 3..7, blue in 8..12.
    r = (pixel >> 3) & 31
    g = ((pixel & 7) << 3) | ((pixel >> 13) & 7)
    b = (pixel >> 8) & 31
    base = alpha * 128
    r = table[base + r]
    g = table[base + 32 + g]
    b = table[base + 96 + b]
    return (r << 3) | (g >> 3) | (b << 8) | ((g & 7) << 13)


class GrayFont:
    height = 24
    width = 24
    Y_height = 24

    def __init__(self, address, count, data_offset, width, height):
        self.width = width
        self.height = height
        self.Y_height = height
        self.glyph_bytes = width * height // 2
        self.address = address
        self.count = count
        self.data_offset = data_offset
        self.index = None
        self.cache = []
        self.black_table = None
        self.ink_color = None
        self.ink_table = None
        self.ink_pixel = 0

    @classmethod
    def open(cls, address):
        header = bytearray(16)
        flash.read(address, header)
        magic, width, height, bpp, flags, count, entry_size, offset = ustruct.unpack('<4sBBBBHHI', header)
        if magic != b'XGF1':
            return None
        if (width not in (24, 26, 30, 32) or height != width or
                (bpp, flags, entry_size) != (4, 0, 4)):
            raise ValueError('invalid XGF1 header')
        if (count < 1 or offset != 16 + count * 4
                or offset + count * (width * height // 2) > 0x200000):
            raise ValueError('invalid XGF1 index')
        return cls(address, count, offset, width, height)

    def _find(self, code):
        if self.index is None:
            index = bytearray(self.count * 4)
            flash.read(self.address + 16, index)
            self.index = index
        lo, hi = 0, self.count
        while lo < hi:
            mid = (lo + hi) // 2
            pos = mid * 4
            value = self.index[pos] | (self.index[pos + 1] << 8)
            if value < code:
                lo = mid + 1
            elif value > code:
                hi = mid
            else:
                return mid, self.index[pos + 2]
        return None

    def glyph(self, char):
        item = self._find(ord(char))
        if item is None:
            item = self._find(63)  # '?' for characters outside the subset
        if item is None:
            return self.width, None
        index, advance = item
        bitmap = bytearray(self.glyph_bytes)
        flash.read(self.address + self.data_offset + index * self.glyph_bytes, bitmap)
        return advance, bitmap

    def _layout(self, text, x, y, image_width, image_height, scale, max_width, radius):
        limit = image_width if max_width is None else min(image_width, x + max_width)
        key = (text, x, y, image_width, image_height, scale, limit, radius)
        for item in self.cache:
            if item[0] == key:
                return item[1]
        anchor, start_y = x, y
        line_height = self.height * scale
        glyphs = []
        total = 0
        last = None
        for char in text:
            if last == '\r' and char == '\n':
                last = char
                continue
            last = char
            if char in ('\r', '\n'):
                if y + 2 * line_height > image_height:
                    break
                x, y = anchor, y + line_height
                continue
            advance, bitmap = self.glyph(char)
            advance *= scale
            if x > anchor and x + advance > limit:
                if y + 2 * line_height > image_height:
                    break
                x, y = anchor, y + line_height
            if bitmap is not None and char != ' ':
                glyphs.append((x, y, bitmap))
            x += advance
            total += advance
        result = (None, 0, 0, 0, 0, (max(0, total - scale), (x - scale, y)))
        if glyphs:
            left = max(0, min(g[0] for g in glyphs) - radius)
            top = max(0, min(g[1] for g in glyphs) - radius)
            right = min(limit, max(g[0] for g in glyphs) + line_height + radius)
            bottom = min(image_height, max(g[1] for g in glyphs) + line_height + radius)
            w, h = max(0, right - left), max(0, bottom - top)
            mask = bytearray(w * h)
            for gx, gy, bitmap in glyphs:
                for row in range(self.height):
                    for col in range(self.width):
                        packed = bitmap[row * (self.width // 2) + (col >> 1)]
                        alpha = (packed >> 4) if not (col & 1) else (packed & 15)
                        if not alpha:
                            continue
                        for sy in range(scale):
                            py = gy + row * scale + sy - top
                            for sx in range(scale):
                                px = gx + col * scale + sx - left
                                if 0 <= px < w and 0 <= py < h:
                                    pos = py * w + px
                                    if alpha > (mask[pos] >> 4):
                                        mask[pos] = (alpha << 4) | (mask[pos] & 15)
                                if radius:
                                    for ny in range(max(0, py - radius), min(h, py + radius + 1)):
                                        base = ny * w
                                        for nx in range(max(0, px - radius), min(w, px + radius + 1)):
                                            pos = base + nx
                                            if alpha > (mask[pos] & 15):
                                                mask[pos] = (mask[pos] & 240) | alpha
            result = (mask, left, top, w, h, result[5])
        # Keep only two small text masks; do not retain framebuffers.
        if result[0] is None or len(result[0]) <= 16384:
            self.cache.insert(0, (key, result))
            if len(self.cache) > 2:
                self.cache.pop()
        return result

    def draw(self, text, x, y, img, color, scale, max_width, radius):
        width, height = img.width(), img.height()
        mask, left, top, w, h, result = self._layout(
            text, x, y, width, height, scale, max_width, radius)
        if mask is None or not w or not h:
            return result
        # This port's to_bytes() exposes the image's live backing buffer.
        # Keep img alive, never resize the returned bytearray.
        pixels = img.to_bytes()
        if len(pixels) != width * height * 2:
            raise ValueError('XGF1 requires an RGB565 image')
        color = tuple(color)
        if self.black_table is None:
            self.black_table = _blend_table((0, 0, 0))
        if self.ink_color != color:
            self.ink_table = _blend_table(color)
            r, g, b = color[0] >> 3, color[1] >> 2, color[2] >> 3
            self.ink_pixel = (r << 3) | (g >> 3) | (b << 8) | ((g & 7) << 13)
            self.ink_color = color
        black, ink, solid = self.black_table, self.ink_table, self.ink_pixel
        for row in range(h):
            dst = ((top + row) * width + left) * 2
            src = row * w
            for col in range(w):
                coverage = mask[src + col]
                if coverage:
                    fg, edge = coverage >> 4, coverage & 15
                    pixel = pixels[dst] | (pixels[dst + 1] << 8)
                    if fg == 15:
                        pixel = solid
                    else:
                        if edge == 15:
                            pixel = 0
                        elif edge:
                            pixel = _blend_pixel(pixel, edge, black)
                        if fg:
                            pixel = _blend_pixel(pixel, fg, ink)
                    pixels[dst] = pixel & 255
                    pixels[dst + 1] = pixel >> 8
                dst += 2
        return result
