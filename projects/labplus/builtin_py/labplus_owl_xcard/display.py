import flash
import ustruct

class Font(object):

    def __init__(self, font_address=0x400000):
        self.font_address = font_address
        buffer = bytearray(18)
        flash.read(self.font_address, buffer)
        self.header, \
            self.height, \
            self.width, \
            self.baseline, \
            self.x_height, \
            self.Y_height, \
            self.first_char,\
            self.last_char = ustruct.unpack('4sHHHHHHH', buffer)
        self.first_char_info_address = self.font_address + 18

    def GetCharacterData(self, c):
        uni = ord(c)
        # if uni not in range(self.first_char, self.last_char):
        #     return None
        if (uni < self.first_char or uni > self.last_char):
            return None
        char_info_address = self.first_char_info_address + \
            (uni - self.first_char) * 6
        buffer = bytearray(6)
        flash.read(char_info_address, buffer)
        ptr_char_data, len = ustruct.unpack('IH', buffer)
        if (ptr_char_data) == 0 or (len == 0):
            return None
        buffer = bytearray(len)
        flash.read(ptr_char_data + self.font_address, buffer)
        return buffer

# 加载字体
_font_magic = bytearray(4)
flash.read(0xa50000, _font_magic)
_gray_font = None
if _font_magic == b'XGF1':
    from gray_font import GrayFont
    _gray_font = GrayFont.open(0xa50000)
font_noto_sans = _gray_font if _gray_font is not None else Font(font_address=0xa50000)

# 提示文字使用白色和黑色描边。
PROMPT_TEXT_COLOR = (255, 255, 255)
PROMPT_OUTLINE_COLOR = (0, 0, 0)
PROMPT_OUTLINE_WIDTH = 1


def _draw_glyph_runs(data, x, y, height, scale, img, color, radius, right, bottom):
    """按字形横向连续像素绘制，描边和文字共用相同的裁剪范围。"""
    width, stride = ustruct.unpack('HH', data[:4])
    for row in range(height):
        start = -1
        for col in range(width + 1):
            filled = col < width and (data[4 + row * stride + (col >> 3)] & (0x80 >> (col & 7)))
            if filled and start < 0:
                start = col
            elif not filled and start >= 0:
                left = max(0, x + start * scale - radius)
                top = max(0, y + row * scale - radius)
                end_x = min(right, x + col * scale + radius)
                end_y = min(bottom, y + (row + 1) * scale + radius)
                if end_x > left and end_y > top:
                    img.draw_rectangle((left, top, end_x - left, end_y - top), color=color, fill=True)
                start = -1

def _draw_legacy_cjk(s, x, y, img, color=(255, 255, 255), scale=2, max_width=None, outline_width=0):
    """Draw_CJK_String 在img上显示unicode字符串,支持CJK字符集
    
    Parameters
    ----------
    s : string
        要显示的字符串
    x : int
        字符串起始x坐标
    y : int
        字符串起始y坐标
    img : image
        绘图image对象,字符串被渲染到该图像
    color : tuple, optional
        RGB888, by default (255, 255, 255)
    scale : int, optional
        字号缩放倍数，只支持 1、2、3，默认为 2
    max_width : int, optional
        单行最大宽度（像素）；默认从 x 绘制到图像右边界，超出后自动换行
    outline_width : int, optional
        黑色描边宽度，单位像素，支持 0、1、2；默认 0。
    
    Returns
    -------
    (width, (xe,ye))
        width,字符串总宽度（像素，已按 scale 缩放）
        (xe,ye),字符串结束位置坐标
    
    Raises
    ------
    ValueError
        scale 不是 1、2 或 3
    Exception
        字体加载失败
    """
    if type(scale) is not int or scale not in (1, 2, 3):
        raise ValueError('scale must be 1, 2 or 3')
    if type(outline_width) is not int or outline_width not in (0, 1, 2):
        raise ValueError('outline_width must be 0, 1 or 2')
    font = font_noto_sans
    if font is None:
        raise Exception('font load failed')
    str_width = 0
    anchor = x
    image_width = img.width()
    image_height = img.height()
    if max_width is not None:
        if type(max_width) is not int or max_width <= 0:
            raise ValueError('max_width must be a positive integer')
        line_limit = min(image_width, anchor + max_width)
    else:
        line_limit = image_width
    line_height = max(font.Y_height, font.height) * scale
    glyph_height = font.height * scale
    glyphs = [] if outline_width else None
    last = None
    # 从s中取字符
    for c in s:
        # 处理连续的\r\n
        if last == '\r' and c == '\n':
            last = c
            continue
        # 处理\r或\n
        if c == '\r' or c == '\n':
            next_y = y + line_height
            if next_y + glyph_height > image_height:
                break
            x = anchor
            y = next_y
            last = c
            continue
        # 获取字符位图
        data = font.GetCharacterData(c)
        last = c
        # 无数据的字符跳过一个字体字符宽度
        if data is None:
            advance = font.width * scale
            if x > anchor and x + advance > line_limit:
                next_y = y + line_height
                if next_y + glyph_height > image_height:
                    break
                x = anchor
                y = next_y
            x += advance
            str_width += advance
            continue
        width, bytes_per_line = ustruct.unpack('HH', data[:4]) # width,字符宽度,字符每行占用的字节数
        advance = (width + 1) * scale
        if x > anchor and x + advance > line_limit:
            next_y = y + line_height
            if next_y + glyph_height > image_height:
                break
            x = anchor
            y = next_y
    
        if glyphs is not None:
            glyphs.append((data, x, y))
        else:
            for h in range(0, font.height):
                w = 0
                i = 0
                while w < width:
                    mask = data[4 + h * bytes_per_line + i]
                    if (width - w) >= 8:
                        n = 8
                    else:
                        n = width - w
                    for p in range(0, n):
                        if (mask & 0x80) != 0:
                            cx = x + (w + p) * scale
                            cy = y + h * scale
                            for dy in range(scale):
                                for dx in range(scale):
                                    px, py = cx + dx, cy + dy
                                    if (0 <= px < line_limit and px < image_width
                                            and 0 <= py < image_height):
                                        img.set_pixel(px, py, color)
                        mask = mask << 1
                    w = w + 8
                    i = i + 1
        x += advance
        str_width += advance
    if glyphs is not None:
        # 先绘制整段黑边，再绘制字面，避免相邻字形的描边覆盖白字。
        for ink, radius in ((PROMPT_OUTLINE_COLOR, outline_width), (color, 0)):
            for data, gx, gy in glyphs:
                _draw_glyph_runs(data, gx, gy, font.height, scale, img, ink, radius, line_limit, image_height)
    return (max(0, str_width - scale), (x - scale, y))

def Draw_CJK_String(s, x, y, img, color=(255, 255, 255), scale=1, max_width=None, outline_width=0):
    """Draw text at 1x of the 32px font, with optional black outline."""
    if type(scale) is not int or scale not in (1, 2, 3):
        raise ValueError('scale must be 1, 2 or 3')
    if type(outline_width) is not int or outline_width not in (0, 1, 2):
        raise ValueError('outline_width must be 0, 1 or 2')
    if max_width is not None and (type(max_width) is not int or max_width <= 0):
        raise ValueError('max_width must be a positive integer')
    if _gray_font is not None:
        return _gray_font.draw(s, x, y, img, color, scale, max_width, outline_width)
    # Custom legacy model images still contain the original 16px font.
    return _draw_legacy_cjk(s, x, y, img, color, 2 if scale == 1 else scale,
                            max_width, outline_width)



def Draw_Prompt_Line(s, x, y, img):
    """Draw a prompt and return a safe y position for the next line."""
    _, (_, last_y) = Draw_CJK_String(s, x, y, img, color=PROMPT_TEXT_COLOR, scale=1,
                                     outline_width=PROMPT_OUTLINE_WIDTH)
    return last_y + (_gray_font.height if _gray_font is not None else max(font_noto_sans.Y_height, font_noto_sans.height) * 2) + 4
