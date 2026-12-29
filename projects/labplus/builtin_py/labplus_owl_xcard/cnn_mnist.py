import gc
import math

try:
    from display import Draw_CJK_String, PROMPT_TEXT_COLOR
except ImportError:
    # Allows host-side source checks without the K210 display module.
    Draw_CJK_String = None
    PROMPT_TEXT_COLOR = (255, 255, 255)


class CNN_MNIST:
    MODEL_ADDR = 0x610000
    MODEL_INPUT_SIZE = 112
    ROI = (88, 48, 144, 144)
    MIN_CONTRAST = 100
    MIN_CONFIDENCE = 0.95
    CONFIRM_FRAMES = 3

    def __init__(self, sensor, kpu, lcd):
        self.sensor, self.kpu, self.lcd = sensor, kpu, lcd
        self.task = None
        self.candidate = None
        self.confirm_count = 0
        try:
            self.task = kpu.load(self.MODEL_ADDR)
            if not kpu.set_outputs(self.task, 0, 1, 1, 10):
                raise ValueError('CNN MNIST output shape invalid')
            sensor.reset(freq=24000000)
            sensor.set_pixformat(sensor.RGB565)
            sensor.set_framesize(sensor.QVGA)
            sensor.set_windowing((320, 240))
            sensor.set_vflip(0)
            sensor.set_hmirror(0)
            sensor.run(1)
            sensor.skip_frames(30)
        except Exception:
            try:
                self.__del__()
            except Exception:
                raise RuntimeError('KPU_RELEASE_FAILED')
            raise

    def _scores(self, gray):
        model_img = gray.resize(self.MODEL_INPUT_SIZE, self.MODEL_INPUT_SIZE)
        model_img.invert()
        model_img.strech_char(1)
        model_img.pix_to_ai()
        output = self.kpu.forward(self.task, model_img)[:]
        if len(output) != 10:
            raise ValueError('CNN MNIST output must contain 10 values')
        maximum = max(output)
        weights = [math.exp(value - maximum) for value in output]
        total = sum(weights)
        return [value / total for value in weights]

    def recognize(self):
        img = self.sensor.snapshot()
        roi = img.copy(roi=self.ROI)
        gray = roi.to_grayscale()
        hist = gray.get_histogram()
        contrast = hist.get_percentile(0.98).value() - hist.get_percentile(0.02).value()
        result, score = None, 0
        color, label = (255, 0, 0), '检测中'
        if contrast < self.MIN_CONTRAST:
            self.candidate, self.confirm_count = None, 0
        else:
            scores = self._scores(gray)
            confidence = max(scores)
            digit = scores.index(confidence)
            if confidence < self.MIN_CONFIDENCE:
                self.candidate, self.confirm_count = None, 0
                label = '检测中'
            else:
                if self.candidate == digit:
                    self.confirm_count = min(self.confirm_count + 1, self.CONFIRM_FRAMES)
                else:
                    self.candidate, self.confirm_count = digit, 1
                color = (255, 255, 0)
                if self.confirm_count >= self.CONFIRM_FRAMES:
                    result, score = digit, min(100, int(round(confidence * 100)))
                    color, label = (0, 255, 0), '识别数字：%d（%.1f%%）' % (digit, confidence * 100)
                else:
                    label = '检测中'
        img.draw_rectangle(self.ROI, color=color, thickness=2)
        if Draw_CJK_String is None:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if dx or dy:
                        img.draw_string(4 + dx, 3 + dy, label, color=(0, 0, 0), scale=2)
            img.draw_string(4, 3, label, color=PROMPT_TEXT_COLOR, scale=2)
        else:
            Draw_CJK_String(label, 4, 3, img, color=PROMPT_TEXT_COLOR, outline_width=1)
        self.lcd.display(img)
        gc.collect()
        return result, score

    def __del__(self):
        task = getattr(self, 'task', None)
        if task is not None:
            self.kpu.deinit(task)
            self.task = None
