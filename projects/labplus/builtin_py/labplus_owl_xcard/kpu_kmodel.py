import time
from display import Draw_Prompt_Line

BUILTIN_MODEL_ADDR = 0xC50000
# 正式模型替换并确认类别顺序后才开启果蔬文案。
FRUIT_MODEL_IS_PLACEHOLDER = True
FRUIT_CLASS_LABELS = ('识别到好果蔬', '识别到坏果蔬')


class KPU_KMODEL(object):
    """Run XCard's bundled fruit-sorting classifier from fixed Flash storage."""

    def __init__(self, sensor=None, kpu=None, lcd=None, width=192, height=192):
        from Maix import utils
        if (type(width) is not int or type(height) is not int
                or width != 192 or height != 192):
            raise ValueError('placeholder model requires a 192x192 input window')
        utils.gc_heap_size(0x55000)
        self.lcd = lcd
        self.sensor = sensor
        self.kpu = kpu
        self.task = None
        self.width = width
        self.height = height
        try:
            self.kpu.memtest()
            self.task = self.kpu.load(BUILTIN_MODEL_ADDR)
            self.lcd.clear()
            self.change_camera()
        except Exception:
            try:
                self.__del__()
            except Exception as release_error:
                print("[model init release]", release_error)
                raise RuntimeError("KPU_RELEASE_FAILED")
            raise

    def recognize(self):
        img = self.sensor.snapshot()
        values = self.kpu.forward(self.task, img)[:]
        result, percent = None, None
        label = '检测中'
        if values:
            score = max(values)
            model_id = values.index(score)
            if score >= 0.7:
                result, percent = model_id, int(round(score, 2) * 100)
                if not FRUIT_MODEL_IS_PLACEHOLDER and model_id < len(FRUIT_CLASS_LABELS):
                    label = FRUIT_CLASS_LABELS[model_id]
        Draw_Prompt_Line(label, 4, 5, img)
        self.lcd.display(img, oft=(30, 20))
        return result, percent

    def __del__(self):
        task = getattr(self, "task", None)
        if task is not None:
            self.task = None
            self.kpu.deinit(task)

    def change_camera(self):
        self.sensor.reset(freq=24000000)
        self.sensor.set_pixformat(self.sensor.RGB565)
        self.sensor.set_framesize(self.sensor.QVGA)
        self.sensor.set_windowing((self.width, self.height))
        self.sensor.skip_frames(30)
        self.sensor.run(1)
        time.sleep(1)
