from Maix import GPIO
from fpioa_manager import fm
import time
import gc
import os
import ubinascii
from display import Draw_CJK_String, PROMPT_TEXT_COLOR

class Self_learning_classifier(object):
  WORKSPACE_SLOTS = 16
  MATCH_THRESHOLD = 6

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
        if type(threshold) not in (int, float) or threshold != self.MATCH_THRESHOLD:
          raise ValueError('self learning threshold is fixed at 6')
        self.threshold = self.MATCH_THRESHOLD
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
        self._class_press_seq = self._class_press_handled = 0
        self._sample_press_seq = self._sample_press_handled = 0
        self._class_press_last_ms = self._sample_press_last_ms = None
        self._class_irq_registered = self._sample_irq_registered = False
        self._class_irq_callback = self._class_button_irq
        self._sample_irq_callback = self._sample_button_irq
        self.key.irq(handler=self._class_irq_callback, trigger=GPIO.IRQ_FALLING)
        self._class_irq_registered = True
        self.key_b.irq(handler=self._sample_irq_callback, trigger=GPIO.IRQ_FALLING)
        self._sample_irq_registered = True
        self._capture_feedback = None
        self._capture_feedback_started = 0

        # A selected workspace resumes its own saved classifier, when present.
        if self.storage_path is not None and self._workspace_has_data(self.storage_path):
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
    Draw_CJK_String(text, 4, 4, self.img, color=PROMPT_TEXT_COLOR, scale=1, outline_width=1)
    self.lcd.display(self.img)

  def start_new_training(self):
    if self.flag_add_class or self.flag_add_sample or self.flag_train:
        raise RuntimeError('classifier training already in progress')
    if self.storage_path is not None:
        occupied = [self._classifier_exists(self.storage_path + '.' + str(slot)) or
                    self._classifier_exists(self.storage_path + '.' + str(slot) + '.meta')
                    for slot in range(self.WORKSPACE_SLOTS)]
        if all(occupied):
            self._workspace_save_slot(self.storage_path)
    self.trained = False
    if self.storage_path is not None:
        # A loaded classifier contains the previous samples. Start a fresh
        # classifier while retaining its saved file until training completes.
        self.classifier = None
        gc.collect()
        self.class_num = self.requested_class_num
        self.sample_num = self.requested_sample_num
        self.classifier = self.kpu.classifier(self.model, self.class_num, self.sample_num)
    self._class_press_seq = getattr(self, '_class_press_seq', 0)
    self._sample_press_seq = getattr(self, '_sample_press_seq', 0)
    self._class_press_handled = self._class_press_seq
    self._sample_press_handled = self._sample_press_seq
    self._class_press_last_ms = self._sample_press_last_ms = None
    self._capture_feedback = None
    self.flag_add_class = 1

  def _class_button_irq(self, pin):
    if not getattr(self, 'flag_add_class', 0):
        return
    now = time.ticks_ms()
    if self._class_press_last_ms is None or time.ticks_diff(now, self._class_press_last_ms) >= 200:
        self._class_press_last_ms = now
        self._class_press_seq = (self._class_press_seq + 1) & 255

  def _sample_button_irq(self, pin):
    if not getattr(self, 'flag_add_sample', 0):
        return
    now = time.ticks_ms()
    if self._sample_press_last_ms is None or time.ticks_diff(now, self._sample_press_last_ms) >= 200:
        self._sample_press_last_ms = now
        self._sample_press_seq = (self._sample_press_seq + 1) & 255

  def _show_capture_prompt(self, prompt):
    if (self._capture_feedback is not None and
            time.ticks_diff(time.ticks_ms(), self._capture_feedback_started) < 2000):
        self._show_message(self._capture_feedback)
    else:
        self._capture_feedback = None
        self._show_message(prompt)

  def add_class_img(self):
    self.flag_add_class = 1
    self.flag_add_sample = 0
    # while True:
    sequence = self._class_press_seq
    pressed = sequence != self._class_press_handled
    self._class_press_handled = sequence
    self.img = self.sensor.snapshot()
    if pressed:
        index = self.classifier.add_class_img(self.img)
        self._capture_feedback = '已添加结果{0}'.format(index + 1)
        self._capture_feedback_started = time.ticks_ms()
        self._show_message(self._capture_feedback)
        if index >= self.class_num-1:
            self.flag_add_class = 0
            self._sample_press_handled = self._sample_press_seq
            self.flag_add_sample = 1
        return
    self._show_capture_prompt('按S1依次录入类别')
   
  # capture self.img
  def add_sample_img(self):
    self.flag_add_sample = 1
    # while True:
    sequence = self._sample_press_seq
    pressed = sequence != self._sample_press_handled
    self._sample_press_handled = sequence
    self.img = self.sensor.snapshot()
    if pressed:
        index = self.classifier.add_sample_img(self.img)
        self._capture_feedback = '已采集样本:{0}'.format(index+1)
        self._capture_feedback_started = time.ticks_ms()
        self._show_message(self._capture_feedback)
        if index >= self.sample_num-1:
            self.flag_add_sample = 0
            self.flag_train=1
        return
    self._show_capture_prompt('按S2录入训练样本')

  # train
  def train(self):
    self._operation_stage = 'train'
    try:
      self.classifier.train()
    finally:
      self.flag_train=0
    if self.storage_path is not None:
      self._operation_stage = 'save'
      self.save_classifier(self.storage_path)
    self.trained = True
    self._operation_stage = None

  def predict(self):
    gc.collect()
    self.img = self.sensor.snapshot()
    if not self.trained:
        self._show_message('请先录入训练')
        return None, None
    res_index = None
    min_dist = None
    res_index, min_dist = self.classifier.predict(self.img)
    if res_index >= 0 and min_dist <= self.MATCH_THRESHOLD :
        
      if(min_dist <= self.MATCH_THRESHOLD):
        self._show_message('结果{0}'.format(res_index + 1))
        print('识别到id:{0}'.format(res_index))
        return res_index,min_dist
    else:
        self._show_message('检测中')
        return None,None

  def save_classifier(self, name="classes.classifier"):
    if self.storage_path is not None:
      if name != self.storage_path:
        raise ValueError('classifier workspace path mismatch')
      self._save_workspace_classifier(name)
    else:
      self.classifier.save(name)
    self._operation_stage = 'success display'
    self.img = self.sensor.snapshot()
    self._show_message('保存模型成功')
    time.sleep_ms(1500)

  def _classifier_exists(self, name):
    if not name.startswith('/flash/'):
      return False
    try:
      os.stat(name)
      return True
    except OSError as error:
      if error.args and error.args[0] == 2:
        return False
      raise

  def _workspace_has_data(self, name):
    if self._classifier_exists(name):
      return True
    return any(self._classifier_exists(name + '.' + str(slot) + suffix)
               for slot in range(self.WORKSPACE_SLOTS) for suffix in ('', '.meta'))

  def _file_checksum(self, path):
    size = 0
    crc = 0
    with open(path, 'rb') as source:
      while True:
        chunk = source.read(512)
        if not chunk:
          break
        size += len(chunk)
        crc = ubinascii.crc32(chunk, crc)
    return size, crc & 0xffffffff

  def _workspace_records(self, name):
    records = []
    for slot in range(self.WORKSPACE_SLOTS):
      data = name + '.' + str(slot)
      meta = data + '.meta'
      if not self._classifier_exists(meta) or not self._classifier_exists(data):
        continue
      with open(meta, 'rb') as source:
        line = source.read(96)
      try:
        parts = line.split()
        if len(parts) == 5 and parts[0] == b'2':
          header = b' '.join(parts[:4])
          if (ubinascii.crc32(header) & 0xffffffff) != int(parts[4]):
            continue
        elif len(parts) != 4 or parts[0] != b'1':
          continue
        generation, size, crc = (int(part) for part in parts[1:4])
        if generation < 1 or size < 1 or not 0 <= crc <= 0xffffffff:
          continue
      except (ValueError, OverflowError):
        continue
      if self._file_checksum(data) == (size, crc):
        records.append((generation, slot, data))
    records.sort(reverse=True)
    return records

  def _workspace_save_slot(self, name):
    records = self._workspace_records(name)
    active = None
    operational_error = None
    unloadable = []
    # A checksum-valid file can still be rejected by the native loader. Keep
    # the newest loadable generation, rather than overwriting a fallback.
    for record in records:
      try:
        candidate, class_num, sample_num = self.kpu.classifier.load(self.model, record[2])
        try:
          if not 2 <= class_num <= 255 or sample_num < 1:
            raise ValueError('invalid saved classifier parameters')
        finally:
          del candidate
          gc.collect()
        if active is None:
          active = record
      except Exception as error:
        unloadable.append(record[1])
        if not isinstance(error, ValueError):
          operational_error = error
    if records and active is None:
      if operational_error is not None:
        raise operational_error
    slot = None
    # Reuse the oldest verified, loadable generation other than the active one.
    for record in reversed(records):
      if active is not None and record[1] != active[1] and record[1] not in unloadable:
        slot = record[1]
        break
    if slot is None:
      # Incomplete or otherwise unverified files are retained for recovery.
      for index in range(self.WORKSPACE_SLOTS):
        path = name + '.' + str(index)
        if not self._classifier_exists(path) and not self._classifier_exists(path + '.meta'):
          slot = index
          break
    if slot is None:
      raise OSError('unverified classifier data preserved; no safe save slot')
    generation = records[0][0] + 1 if records else 1
    return slot, generation

  def _save_workspace_classifier(self, name):
    self._operation_stage = 'select slot'
    slot, generation = self._workspace_save_slot(name)
    data = name + '.' + str(slot)
    meta = data + '.meta'
    if self._classifier_exists(meta):
      os.remove(meta)
    self._operation_stage = 'write classifier'
    self.classifier.save(data)
    self._operation_stage = 'checksum classifier'
    size, crc = self._file_checksum(data)
    if size <= 0:
      raise OSError('empty classifier file')
    # Verify the native loader accepts the file before publishing its metadata.
    self._operation_stage = 'load classifier'
    candidate, class_num, sample_num = self.kpu.classifier.load(self.model, data)
    try:
      if class_num != self.class_num or sample_num != self.sample_num:
        raise ValueError('saved classifier parameters do not match')
    finally:
      del candidate
      gc.collect()
    header = '2 {} {} {}'.format(generation, size, crc)
    header_crc = ubinascii.crc32(header.encode('ascii')) & 0xffffffff
    self._operation_stage = 'write metadata'
    with open(meta, 'w') as target:
      target.write('{} {}\n'.format(header, header_crc))
      target.flush()
    self._operation_stage = 'verify metadata'
    if (generation, slot, data) not in self._workspace_records(name):
      raise OSError('classifier commit verification failed')

  def load_classifier(self, name="classes.classifier"):
    if self.storage_path is not None:
      if name != self.storage_path:
        raise ValueError('classifier workspace path mismatch')
      records = self._workspace_records(name)
      candidates = [record[2] for record in records]
      if self._classifier_exists(name):
        candidates.append(name)
      if not candidates and self._workspace_has_data(name):
        # A first interrupted save and damaged old metadata are indistinguishable.
        # Enter untrained, keep every file, and only save into an empty slot.
        self.trained = False
        self.img = self.sensor.snapshot()
        self._show_message('数据待恢复 请重新录入')
        return False
    else:
      candidates = [name] if self._classifier_exists(name) else []
    if candidates:
      self.trained = False
      self.classifier = None
      gc.collect()
      last_error = None
      operational_error = None
      for path in candidates:
        try:
          candidate, class_num, sample_num = self.kpu.classifier.load(self.model, path)
          if self.storage_path is not None and (not 2 <= class_num <= 255 or sample_num < 1):
            del candidate
            gc.collect()
            raise ValueError('invalid saved classifier parameters')
          self.classifier, self.class_num, self.sample_num = candidate, class_num, sample_num
          break
        except Exception as error:
          last_error = error
          if not isinstance(error, ValueError):
            operational_error = error
      else:
        if self.storage_path is None or operational_error is not None:
          raise operational_error if operational_error is not None else last_error
        self.class_num = self.requested_class_num
        self.sample_num = self.requested_sample_num
        self.classifier = self.kpu.classifier(self.model, self.class_num, self.sample_num)
        self.img = self.sensor.snapshot()
        self._show_message('数据待恢复 请重新录入')
        return False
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
    self.flag_add_class = self.flag_add_sample = 0
    button_release_failed = False
    for flag, key_name, callback in (('_class_irq_registered', 'key', '_class_irq_callback'),
                                     ('_sample_irq_registered', 'key_b', '_sample_irq_callback')):
        if getattr(self, flag, False):
            setattr(self, flag, False)
            try:
                key = getattr(self, key_name)
                key.disirq()
                key.irq(handler=None)
                key.disirq()
                setattr(self, callback, None)
            except Exception as error:
                print('[classifier button release]', error)
                button_release_failed = True
    if getattr(self, "classifier", None) is not None:
        # Native classifier objects have a GC finaliser; do not call it twice.
        self.classifier = None
        gc.collect()
    task = getattr(self, "model", None)
    if task is not None:
        self.kpu.deinit(task)
        self.model = None
    self.img = None
    if button_release_failed:
        raise RuntimeError('classifier button release failed')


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
