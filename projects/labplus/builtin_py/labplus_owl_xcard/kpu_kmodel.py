import time
from display import PROMPT_TEXT_COLOR

BUILTIN_MODEL_ADDR = 0xC50000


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
        if not values:
            return None, None
        score = max(values)
        model_id = values.index(score)
        if score >= 0.7:
            img.draw_string(5, 5, "id:%s" % model_id,
                            color=PROMPT_TEXT_COLOR, scale=2)
            self.lcd.display(img, oft=(30, 20))
            return model_id, int(round(score, 2) * 100)
        self.lcd.display(img, oft=(30, 20))
        return None, None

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
