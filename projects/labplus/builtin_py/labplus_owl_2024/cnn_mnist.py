import gc
import math


class CNN_MNIST:
    MODEL_PATH = '/sd/uint8_mnist_cnn_model.kmodel'
    ROI = (40, 40, 144, 144)
    MIN_CONTRAST = 100
    MIN_CONFIDENCE = 0.98
    CONFIRM_FRAMES = 10

    def __init__(self, sensor, kpu, lcd):
        self.sensor, self.kpu, self.lcd = sensor, kpu, lcd
        self.task = None
        self.candidate = None
        self.confirm_count = 0
        try:
            self.task = kpu.load(self.MODEL_PATH)
            if not kpu.set_outputs(self.task, 0, 1, 1, 10):
                raise ValueError('CNN MNIST output shape invalid')
            sensor.reset(freq=24000000)
            sensor.set_pixformat(sensor.RGB565)
            sensor.set_framesize(sensor.QVGA)
            sensor.set_windowing((224, 224))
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

    def recognize(self):
        img = self.sensor.snapshot()
        roi = img.copy(roi=self.ROI)
        gray = roi.to_grayscale()
        hist = gray.get_histogram()
        contrast = hist.get_percentile(0.98).value() - hist.get_percentile(0.02).value()
        result, score = None, 0
        color, label = (255, 0, 0), 'No digit'
        if contrast < self.MIN_CONTRAST:
            self.candidate, self.confirm_count = None, 0
        else:
            model_img = gray.resize(112, 112)
            model_img.invert()
            model_img.strech_char(1)
            model_img.pix_to_ai()
            output = self.kpu.forward(self.task, model_img)[:]
            if len(output) != 10:
                raise ValueError('CNN MNIST output must contain 10 values')
            maximum = max(output)
            digit = output.index(maximum)
            weights = [math.exp(value - maximum) for value in output]
            confidence = weights[digit] / sum(weights)
            if confidence < self.MIN_CONFIDENCE:
                self.candidate, self.confirm_count = None, 0
                label = 'Uncertain'
            else:
                if self.candidate == digit:
                    self.confirm_count = min(self.confirm_count + 1, self.CONFIRM_FRAMES)
                else:
                    self.candidate, self.confirm_count = digit, 1
                color = (255, 255, 0)
                if self.confirm_count >= self.CONFIRM_FRAMES:
                    result, score = digit, min(100, int(round(confidence * 100)))
                    color, label = (0, 255, 0), '%d: %.1f%%' % (digit, confidence * 100)
                else:
                    label = 'Checking %d/%d' % (self.confirm_count, self.CONFIRM_FRAMES)
        img.draw_rectangle(self.ROI, color=color, thickness=2)
        img.draw_string(4, 3, label, color=color, scale=2)
        self.lcd.display(img)
        gc.collect()
        return result, score

    def __del__(self):
        task = getattr(self, 'task', None)
        if task is not None:
            self.kpu.deinit(task)
            self.task = None
