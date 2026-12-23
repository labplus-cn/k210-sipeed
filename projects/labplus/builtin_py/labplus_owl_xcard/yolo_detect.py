import time
import ustruct
from display import Draw_CJK_String, PROMPT_TEXT_COLOR, font_noto_sans

class YOLO_DETECT(object):
    def __init__(self,sensor,kpu,lcd):
        try:
            self.lcd =lcd
            self.sensor = sensor
            self.kpu = kpu
            self.kpu.memtest()
            self.clock = time.clock()
            self.classes = ['飞机', '自行车', '鸟', '船', '瓶子', '公交车', '汽车', '猫', '椅子', '奶牛',
                            '餐桌', '狗', '马', '摩托', '人', '盆栽', '羊', '沙发', '火车', '电视']
            self.label_widths = []
            for label in self.classes:
                width = 0
                for char in label:
                    glyph = font_noto_sans.GetCharacterData(char)
                    if glyph is None:
                        raise ValueError('YOLO label glyph missing from font')
                    glyph_width, _ = ustruct.unpack('HH', glyph[:4])
                    width += (glyph_width + 1) * 2
                self.label_widths.append(width)
            self.task = self.kpu.load(0x450000)
            self.anchor = (1.08, 1.19, 3.42, 4.41, 6.63, 11.38, 9.42, 5.11, 16.62, 10.52)
            a = self.kpu.init_yolo2(self.task, 0.5, 0.3, 5, self.anchor)
            self.change_camera()
            time.sleep(0.5)
        except Exception:
            try:
                self.__del__()
            except Exception as release_error:
                print("[model init release]", release_error)
                raise RuntimeError("KPU_RELEASE_FAILED")
            raise
        # self.kpu.memtest()
    
    def recognize(self):
        self.clock.tick()
        # self.kpu.memtest()
        img = self.sensor.snapshot()
        code = self.kpu.run_yolo2(self.task, img)
        if code:
            for i in code:
                img.draw_rectangle(i.rect(), color=(0,255,0), thickness=2)
            # Use 2x glyph widths and font height to avoid overlapping labels.
            occupied = []
            for i in code:
                label = self.classes[i.classid()]
                width = self.label_widths[i.classid()]
                height = font_noto_sans.height * 2
                max_x = max(0, img.width() - width)
                preferred_x = min(max(0, i.x()), max_x)
                rows = sorted(range(0, img.height() - height + 1, height + 4),
                              key=lambda y: abs(y - i.y()))
                placed = False
                for y in rows:
                    for x in (preferred_x, 0, max_x):
                        if all(x + width <= left or x >= right or
                               y + height <= top or y >= bottom
                               for left, top, right, bottom in occupied):
                            Draw_CJK_String(label, x, y, img, color=PROMPT_TEXT_COLOR, scale=2)
                            occupied.append((x, y, x + width, y + height))
                            placed = True
                            break
                    if placed:
                        break
            self.lcd.display(img)
            return code[0].classid(),int(round(code[0].value(),2)*100),code[0].objnum()
            # return code[0].classid(),int(round(code[0].value(),2)*100)
        else:
            a = self.lcd.display(img)
            return None,None,None

    def __del__(self):
        task = getattr(self, "task", None)
        if task is not None:
            self.task = None
            self.kpu.deinit(task)

    def change_camera(self):
        try:
            self.sensor.reset(freq=24000000)
            self.sensor.set_pixformat(self.sensor.RGB565)
            self.sensor.set_framesize(self.sensor.QVGA)
            self.sensor.set_windowing((320,240))
            # self.sensor.set_hmirror(1)
        except Exception as e:
            print("[camera init]", e)
            raise
        
        # if(choice==1 and self.sensor.get_id()==0x2642):
        #     self.sensor.set_vflip(1)
        #     self.sensor.set_hmirror(1)
        self.sensor.skip_frames(30)
        self.sensor.run(1)
