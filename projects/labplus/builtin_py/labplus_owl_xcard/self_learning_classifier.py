from Maix import GPIO
from fpioa_manager import fm
import time
import gc
import os
from display import Draw_CJK_String, PROMPT_TEXT_COLOR

class Self_learning_classifier(object):
  def __init__(self, kpu=None, lcd=None, sensor=None, class_num=2, sample_num=5, threshold=6, storage_path=None):
    try:
        self.model = None
        self.classifier = None
        self.storage_path = storage_path
        self.model_addr = 0x850000
        self.class_num = class_num
        self.sample_num = sample_num
        self.requested_class_num = class_num
        self.requested_sample_num = sample_num
        self.trained = False
        self.threshold = threshold
        self.sensor = sensor
        self.kpu = kpu
        self.lcd = lcd
        self.img = None
        gc.collect()

        #A键
        fm.register(13, fm.fpioa.GPIOHS0, force=True)
        self.key = GPIO(GPIO.GPIOHS0, GPIO.PULL_UP)
        #B键
        fm.register(12, fm.fpioa.GPIOHS1, force=True)
        self.key_b = GPIO(GPIO.GPIOHS1, GPIO.PULL_UP)

        self.kpu.memtest()
        gc.collect()
        self.model = self.kpu.load(self.model_addr)
        self.classifier = self.kpu.classifier(self.model, self.class_num, self.sample_num)

        self.change_camera()
        #new
        self.flag_add_class = 0
        self.flag_add_sample = 0
        self.flag_train = 0
        self.flag_save = 0
        self.class_img_num = 0
        self.sample_img_num = 0

        # A selected workspace resumes its own saved classifier, when present.
        if self.storage_path is not None and self._classifier_exists(self.storage_path):
            self.load_classifier(self.storage_path)
        self.kpu.memtest()
    except Exception:
        try:
            self.__del__()
        except Exception as release_error:
            print("[model init release]", release_error)
            raise RuntimeError("KPU_RELEASE_FAILED")
        raise
    
  # snapshot every class
  def _show_message(self, text):
    # Draw after capture/inference so the text never enters model input.
    Draw_CJK_String(text, 4, 4, self.img, color=PROMPT_TEXT_COLOR, scale=2)
    self.lcd.display(self.img)

  def start_new_training(self):
    if self.flag_add_class or self.flag_add_sample or self.flag_train:
        raise RuntimeError('classifier training already in progress')
    self.trained = False
    if self.storage_path is not None:
        # A loaded classifier contains the previous samples. Start a fresh
        # classifier while retaining its saved file until training completes.
        self.classifier = None
        gc.collect()
        self.class_num = self.requested_class_num
        self.sample_num = self.requested_sample_num
        self.classifier = self.kpu.classifier(self.model, self.class_num, self.sample_num)
    self.flag_add_class = 1

  def add_class_img(self):
    self.flag_add_class = 1
    self.flag_add_sample = 0
    # while True:
    self.img = self.sensor.snapshot()
    if self.key.value() == 0:
        time.sleep_ms(30)
        if self.key.value() == 0:
          index = self.classifier.add_class_img(self.img)
          self._show_message('类别已添加 ID:{0}'.format(index))
          time.sleep_ms(3000)
          if index >= self.class_num-1:
            # print("Add class self.img successed.")
            del self.img
            self.flag_add_class = 0
            self.flag_add_sample = 1
          return
    self._show_message('按S1依次录入类别')
   
  # capture self.img
  def add_sample_img(self):
    self.flag_add_sample = 1
    # while True:
    self.img = self.sensor.snapshot()
    if self.key_b.value() == 0:
        time.sleep_ms(30)
        if self.key_b.value() == 0:
          index = self.classifier.add_sample_img(self.img)
          self._show_message('已采集样本:{0}'.format(index+1))
          time.sleep_ms(2000)
          if index >= self.sample_num-1:
            print("Add sample self.img successed.")
            # del self.img
            self.flag_add_sample = 0
            self.flag_train=1
          return
    self._show_message('按S2录入训练样本')

  # train
  def train(self):
    try:
      self.classifier.train()
    finally:
      self.flag_train=0
    if self.storage_path is not None:
      self.save_classifier(self.storage_path)
    self.trained = True

  def predict(self):
    gc.collect()
    self.img = self.sensor.snapshot()
    if not self.trained:
        self._show_message('请先录入训练')
        return None, None
    res_index = None
    min_dist = None
    res_index, min_dist = self.classifier.predict(self.img)
    if res_index >= 0 and min_dist <= self.threshold :
        
      if(min_dist <= self.threshold):
        self._show_message('识别到 ID:{0}'.format(res_index))
        print('识别到id:{0}'.format(res_index))
        return res_index,min_dist
    else:
        self._show_message('未识别到')
        return None,None

  def save_classifier(self, name="classes.classifier"):
    self.classifier.save(name)
    self.img = self.sensor.snapshot()
    self._show_message('保存模型成功')
    time.sleep_ms(1500)

  def _classifier_exists(self, name):
    if not name.startswith('/flash/'):
      return False
    return name[7:] in os.listdir('/flash')

  def load_classifier(self, name="classes.classifier"):
    if self._classifier_exists(name):
      self.trained = False
      self.classifier = None
      gc.collect()
      self.classifier, self.class_num, self.sample_num = self.kpu.classifier.load(self.model, name)
      if self.storage_path is not None:
        if not 2 <= self.class_num <= 255:
          raise ValueError('invalid saved workspace classifier class count')
        if self.class_num != self.requested_class_num:
          # Do not change the old file while creating a fresh classifier.
          # Do not silently predict with a different number of classes.
          self.classifier = None
          gc.collect()
          self.class_num = self.requested_class_num
          self.sample_num = self.requested_sample_num
          self.classifier = self.kpu.classifier(self.model, self.class_num, self.sample_num)
          self.img = self.sensor.snapshot()
          self._show_message('类别数变化 请重新录入')
          time.sleep_ms(1500)
          return False
      self.img = self.sensor.snapshot()
      self._show_message('载入已保存模型')
      time.sleep_ms(1500)
      self.trained = True
      return True
    else:
      self.img = self.sensor.snapshot()
      self._show_message('模型文件不存在')
      time.sleep_ms(1500)
      return False
  
  def __del__(self):
    if getattr(self, "classifier", None) is not None:
        # Native classifier objects have a GC finaliser; do not call it twice.
        self.classifier = None
        gc.collect()
    task = getattr(self, "model", None)
    if task is not None:
        self.kpu.deinit(task)
        self.model = None
    self.img = None


  def change_camera(self):
    try:
      self.sensor.reset(freq=24000000)
    except Exception as e:
      print("[camera init]", e)
      raise
    self.sensor.set_framesize(self.sensor.QVGA)
    self.sensor.set_pixformat(self.sensor.RGB565)
    # self.sensor.set_hmirror(1)
    # if(choice==1 and self.sensor.get_id()==0x2642):
    #   self.sensor.set_vflip(1)
    #   self.sensor.set_hmirror(1)
    
    self.sensor.run(1)
    time.sleep(0.5)
