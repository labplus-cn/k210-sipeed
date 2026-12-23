"""在同一屏幕对比 K210 中文提示的 1、2、3 倍字号。"""

import image
import lcd
import time
from display import Draw_CJK_String, PROMPT_TEXT_COLOR


lcd.init(freq=15000000, invert=1)
lcd.rotation(2)

img = image.Image()
img.clear()

# 每行绘制相同内容，便于直接比较字号。
img.draw_string(5, 8, "1x", color=PROMPT_TEXT_COLOR, scale=1)
Draw_CJK_String("对比 K210 中文提示", 45, 5, img,
                color=PROMPT_TEXT_COLOR, scale=1)

img.draw_string(5, 55, "2x", color=PROMPT_TEXT_COLOR, scale=1)
Draw_CJK_String("对比 K210 中文提示", 45, 48, img,
                color=PROMPT_TEXT_COLOR, scale=2)

img.draw_string(5, 125, "3x", color=PROMPT_TEXT_COLOR, scale=1)
Draw_CJK_String("对比 K210 中文提示", 45, 112, img,
                color=PROMPT_TEXT_COLOR, scale=3)

lcd.display(img)

while True:
    time.sleep_ms(1000)
