import image
import time
from Maix import GPIO
import gc
from fpioa_manager import fm
from display import Draw_CJK_String, Draw_Prompt_Line, PROMPT_TEXT_COLOR

# LAB 通道的有效范围。扩大阈值时需要限制在这个范围内。
LAB_LIMITS = ((0, 100), (-128, 127), (-128, 127))
DEFAULT_THRESHOLD_MARGIN = (4, 8, 8)
BUILTIN_COLOR_NAMES = ('蓝色', '绿色')

class Color(object):
    def __init__(self, lcd=None, sensor=None, record_path=None, read_only=False):
        self.record_path = record_path or '/flash/_color_record.txt'
        self.read_only = bool(read_only)
        self.lcd = lcd
        self.sensor = sensor
        self.roi = [145, 105, 40, 40]
        self.mylist = [0,0,0]
        # green_threshold = (0, 80, -70, -10, -0, 30)
        self.threshold_list = []
        self.color_file_exits = 0
        self.threshold_margin = DEFAULT_THRESHOLD_MARGIN

        fm.register(13, fm.fpioa.GPIOHS0, force=True)
        self.key = GPIO(GPIO.GPIOHS0, GPIO.PULL_UP)
        self._color_irq_registered = False

        self.change_camera()
        self.init_data()
        self.load_data()
        if self.read_only and not self.threshold_list:
            raise OSError('offline built-in color data is empty')
        time.sleep(3)
        self.index = -1
        self.flag_add = 0
        self._color_button_sequence = 0
        self._color_button_handled = 0
        self._color_button_last_ms = None
        self._color_feedback_id = None
        self._color_feedback_started = 0
        self._color_irq_callback = self._color_button_irq
        self.key.irq(handler=self._color_irq_callback, trigger=GPIO.IRQ_FALLING)
        self._color_irq_registered = True

    def set_threshold_margin(self, l=4, a=8, b=8):
        """设置识别时 LAB 阈值的扩展范围，校准文件中的原值不会改变。"""
        margin = (l, a, b)
        if any(not isinstance(value, int) or value < 0 for value in margin):
            raise ValueError("threshold margin must be non-negative integers")
        self.threshold_margin = margin

    def _expanded_threshold(self, threshold):
        expanded = []
        for channel, (margin, limits) in enumerate(zip(self.threshold_margin, LAB_LIMITS)):
            low, high = limits
            expanded.extend((max(low, int(threshold[channel * 2]) - margin),
                             min(high, int(threshold[channel * 2 + 1]) + margin)))
        return tuple(expanded)
    
    def change_camera(self):
        try:
            self.sensor.reset(freq=24000000)
            self.sensor.set_pixformat(self.sensor.RGB565)
            self.sensor.set_framesize(self.sensor.QVGA)
            # self.sensor.set_hmirror(1)
        except Exception as e:
            print("[camera init]", e)
            raise
        
        # if(choice==1 and self.sensor.get_id()==0x2642):
        #     self.sensor.set_vflip(1)
        #     self.sensor.set_hmirror(1)
        # elif(choice==1 and self.sensor.get_id()==0x5640):
        #     self.sensor.set_vflip(0)
        #     self.sensor.set_hmirror(0)
        # else:
        #     self.sensor.set_vflip(0)
        #     self.sensor.set_hmirror(0)
        
        self.sensor.skip_frames(30)
        self.sensor.run(1)


    def _color_button_irq(self, pin):
        if not self.flag_add:
            return
        now = time.ticks_ms()
        if (self._color_button_last_ms is None or
                time.ticks_diff(now, self._color_button_last_ms) >= 200):
            self._color_button_last_ms = now
            self._color_button_sequence = (self._color_button_sequence + 1) & 255

    def __del__(self):
        self.flag_add = 0
        key = getattr(self, 'key', None)
        if key is not None and getattr(self, '_color_irq_registered', False):
            self._color_irq_registered = False
            key.disirq()
            key.irq(handler=None)
            key.disirq()
            self._color_irq_callback = None

    def add_color(self,num=3):
        if self.read_only:
            raise RuntimeError('offline built-in color data is read-only')
        self.flag_add = 1
        self._enrollment_target = num
        sequence = self._color_button_sequence
        pressed = sequence != self._color_button_handled
        self._color_button_handled = sequence
        # self.clear_data()
        mylist = [0,0,0]
        # index = -1
        # while True:
        img = self.sensor.snapshot()

        #创建直方图对象
        color = img.get_histogram(roi=self.roi)

        #计算直方图频道的CDF
        mylist[0]=color.get_percentile(0.5).l_value()
        mylist[1]=color.get_percentile(0.5).a_value()
        mylist[2]=color.get_percentile(0.5).b_value()
        
        rgb=image.lab_to_rgb(mylist)
        #设置识别颜色的区域
        img = img.draw_rectangle(self.roi,image.lab_to_rgb(mylist),2,0)
        Draw_CJK_String('R:{0},G:{1},B:{2}'.format(rgb[0],rgb[1],rgb[2]), 5, 204, img,
                        scale=1, color=PROMPT_TEXT_COLOR, outline_width=1)

        #统计数据对象
        statistics = color.get_statistics()
        LAB = (statistics.l_min(),statistics.l_max(),statistics.a_min(),statistics.a_max(),statistics.b_min(),statistics.b_max())

        status_y = Draw_Prompt_Line('按S1键录入中心框颜色', 4, 5, img)
        # Draw_CJK_String('', 5, 20, img, color=(0, 128, 0))
        if pressed:
            self.save_data(LAB)
            self.index += 1
            self.threshold_list.append(LAB)
            self._color_feedback_id = self.index
            self._color_feedback_started = time.ticks_ms()
            if self.index >= num-1:
                self.index = -1
                self.flag_add = 0
        if (self._color_feedback_id is not None
                and time.ticks_diff(time.ticks_ms(), self._color_feedback_started) < 3000):
            Draw_CJK_String('添加待识别颜色，id：{0}'.format(self._color_feedback_id), 4, status_y, img, color=PROMPT_TEXT_COLOR, outline_width=1)
        else:
            self._color_feedback_id = None
        self.lcd.display(img)
        if not self.flag_add:
            self._color_feedback_id = None
        del img
        gc.collect()

    def recognize(self):
        img=self.sensor.snapshot()
        img_roi = img.copy(roi=self.roi)
        img.draw_rectangle(self.roi,(0,255,0),2,0)
        id = None
        best_pixels = 0
        for i in range(len(self.threshold_list)):
            threshold = self._expanded_threshold(self.threshold_list[i])
            blobs_roi = img_roi.find_blobs([threshold])
            if blobs_roi:
                for b in blobs_roi:
                    pixels = b.pixels()
                    # Allow a smaller solid-color region inside the 40x40 ROI.
                    if pixels >= 600 and pixels > best_pixels:
                        best_pixels = pixels
                        id = i
            del blobs_roi
        if self.read_only:
            label = BUILTIN_COLOR_NAMES[id] if id is not None and id < len(BUILTIN_COLOR_NAMES) else '检测中'
            Draw_Prompt_Line(label, 4, 5, img)
        else:
            status_y = Draw_Prompt_Line('识别中...', 4, 5, img)
            label = '未识别到' if id is None else 'ID：{0}'.format(id)
            Draw_CJK_String(label, 4, status_y, img, color=PROMPT_TEXT_COLOR, outline_width=1)
        self.lcd.display(img)
        del img
        del img_roi
        gc.collect()
        return id
    
        #保存数据
    def save_data(self, record):
        if self.read_only:
            raise RuntimeError('offline built-in color data is read-only')
        if self.record_path == '/flash/xcard_color_creative.txt':
            records = self.threshold_list + [record]
            if len(records) >= self._enrollment_target:
                from xcard_record_store import replace_records
                replace_records(self.record_path, records)
            return
        print('color_record')
        with open(self.record_path, "a") as f:
            f.write(str(record))
            f.write("\n")
            f.close()

    #载入数据
    def load_data(self):
        if(self.color_file_exits):
            path = self.record_path
            if path == '/flash/xcard_color_creative.txt':
                from xcard_record_store import active_path
                path = active_path(path)
            with open(path, "r") as f:
                while(1):
                    line = f.readline()
                    if not line:
                        break
                    self.threshold_list.append(eval(line))
                    time.sleep_ms(5)
                f.close()

    #初始化数据
    def init_data(self):
        import os
        path = self.record_path
        if path == '/flash/xcard_color_creative.txt':
            from xcard_record_store import active_path
            path = active_path(path)
        for v in os.listdir('/flash'):
            if v == path.rsplit('/', 1)[-1]:
                self.color_file_exits = 1
    
        if(self.color_file_exits==0):
            if self.read_only:
                raise OSError('offline built-in color data is missing')
            with open(self.record_path, "w") as f:
                f.close()

    #清空数据
    def clear_data(self):
        if self.read_only:
            raise RuntimeError('offline built-in color data is read-only')
        self._color_button_handled = getattr(self, '_color_button_sequence', 0)
        self._color_button_last_ms = None
        if self.record_path != '/flash/xcard_color_creative.txt':
            with open(self.record_path, "w") as f:
                f.close()
        self.threshold_list = []
        self.index = -1
        time.sleep_ms(3)
