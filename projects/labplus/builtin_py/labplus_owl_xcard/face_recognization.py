# import sensor
import image
# import lcd
# import KPU as kpu
import time
from Maix import GPIO
import gc
from fpioa_manager import fm
from display import Draw_CJK_String, Draw_Prompt_Line, PROMPT_TEXT_COLOR

FACE_RESULT_NO_FACE = 0x00
FACE_RESULT_UNREGISTERED = 0x01
FACE_RESULT_REGISTERED = 0x02

FACE_DATA_USER = 0
FACE_DATA_BUILTIN = 1
FACE_DATA_SOURCE_VALUES = (FACE_DATA_USER, FACE_DATA_BUILTIN)
BUILTIN_FACE_RECORD_PATH = '/flash/xcard_face_builtin.txt'
BUILTIN_FACE_NAMES = ('赵华', '周丽')

# The feature models are shared. The single read-only built-in identity
# database is kept separately from workspace-specific user records.
FACE_DETECTION_MODEL_ADDR = 0x300000
FACE_LANDMARK_MODEL_ADDR = 0x380000
FACE_FEATURE_MODEL_ADDR = 0x3d0000

class Face_recognization(object):
    def __init__(self, sensor=None, kpu=None, lcd=None,
                 task_fd=FACE_DETECTION_MODEL_ADDR,
                 task_ld=FACE_LANDMARK_MODEL_ADDR,
                 task_fe=FACE_FEATURE_MODEL_ADDR,
                 face_num=2, accuracy=80, record_path=None,
                 face_source=0):
        try:
            if face_source not in FACE_DATA_SOURCE_VALUES:
                raise ValueError('invalid face data source')
            self.record_path = record_path or '/flash/_face_record_ftrs.txt'
            self.face_source = face_source
            self.kpu = kpu
            self.lcd = lcd
            self.sensor = sensor
            self.task_fd = self.kpu.load(task_fd)
            self.task_ld = self.kpu.load(task_ld)
            self.task_fe = self.kpu.load(task_fe)
            self.face_num = face_num
            self.clock = time.clock()
            self.anchor = (1.889, 2.5245, 2.9465, 3.94056, 3.99987, 5.3658, 5.155437,
                    6.92275, 6.718375, 9.01025)  # anchor for face detect
            self.dst_point = [(44, 59), (84, 59), (64, 82), (47, 105),
                        (81, 105)]  # standard face key point position
            self.accuracy = accuracy
            self.feature_file_exits = 0

            self.names = ['ID:0', 'ID:1', 'ID:2', 'ID:3', 'ID:4',
                    'ID:5', 'ID:6', 'ID:7', 'ID:8', 'ID:9']

            fm.register(13, fm.fpioa.GPIOHS0, force=True)

            self.key = GPIO(GPIO.GPIOHS0, GPIO.PULL_UP)

            a = self.kpu.init_yolo2(self.task_fd, 0.5, 0.3, 5, self.anchor)
            self.img_face = image.Image(size=(128, 128))
            a = self.img_face.pix_to_ai()
            self.record_ftr = []
            self.record_ftrs = []
            self.builtin_ftrs = []
            self.change_camera()
            if self.face_source == FACE_DATA_USER:
                self.init_data()
                self.load_data()
            else:
                self.load_builtin_data()
            time.sleep(3)

            self.flag_add = 0
            self.tmp_num = 0
            self._face_press_sequence = 0
            self._face_press_handled = 0
            self._face_press_last_ms = None
            self._face_irq_registered = False
            self._face_irq_callback = self._face_button_irq
            self.key.irq(handler=self._face_irq_callback, trigger=GPIO.IRQ_FALLING)
            self._face_irq_registered = True
        except Exception:
            try:
                self.__del__()
            except Exception as release_error:
                print("[model init release]", release_error)
                raise RuntimeError("KPU_RELEASE_FAILED")
            raise

    def add_face1(self):
        if getattr(self, 'face_source', 0) == 1:
            raise RuntimeError('built-in face database is read-only')
        self.clear_data()
        tmp_num = 0
        while True:
            time.sleep_ms(20)
            img = self.sensor.snapshot()
            self.clock.tick()
            code = self.kpu.run_yolo2(self.task_fd, img)
            
            if code:
                for i in code:
                    gc.collect()
                    # 1、Cut face and resize to 128x128
                    a = img.draw_rectangle(i.rect())
                    face_cut = img.cut(i.x(), i.y(), i.w(), i.h())
                    face_cut_128 = face_cut.resize(128, 128)
                    a = face_cut_128.pix_to_ai()
                    # a = img.draw_image(face_cut_128, (0,0))
                    # 2、Landmark for face 5 points
                    fmap = self.kpu.forward(self.task_ld, face_cut_128)
                    plist = fmap[:]
                    le = (i.x() + int(plist[0] * i.w() - 10), i.y() + int(plist[1] * i.h()))
                    re = (i.x() + int(plist[2] * i.w()), i.y() + int(plist[3] * i.h()))
                    nose = (i.x() + int(plist[4] * i.w()), i.y() + int(plist[5] * i.h()))
                    lm = (i.x() + int(plist[6] * i.w()), i.y() + int(plist[7] * i.h()))
                    rm = (i.x() + int(plist[8] * i.w()), i.y() + int(plist[9] * i.h()))
                    a = img.draw_circle(le[0], le[1], 4)
                    a = img.draw_circle(re[0], re[1], 4)
                    a = img.draw_circle(nose[0], nose[1], 4)
                    a = img.draw_circle(lm[0], lm[1], 4)
                    a = img.draw_circle(rm[0], rm[1], 4)
                    # 3、align face to standard position
                    src_point = [le, re, nose, lm, rm]
                    T = image.get_affine_transform(src_point, self.dst_point)
                    a = image.warp_affine_ai(img, self.img_face, T)
                    del T
                    a = self.img_face.ai_to_pix()
                    # a = img.draw_image(img_face, (128,0))
                    del (face_cut_128)
                    # 4、calculate face feature vector
                    fmap = self.kpu.forward(self.task_fe, self.img_face)
                    feature = self.kpu.face_encode(fmap[:])
                    status_y = Draw_Prompt_Line('按S1键添加人脸数据', 4, 5, img)
                    # 5、人脸数据存入库中
                    if self.key.value() == 0:
                        time.sleep_ms(30)
                        if self.key.value() == 0:
                            self.record_ftr = feature
                            self.record_ftrs.append(self.record_ftr)
                            self.save_data(self.record_ftr)
                            # print("add a face.")
                            # a = img.draw_string(5,15, "Add a face, id={0}".format(tmp_num), color=(0, 255, 0), scale=1)
                            Draw_CJK_String('添加人脸数据, id={0}'.format(tmp_num), 4, status_y, img, color=PROMPT_TEXT_COLOR, outline_width=1)
                            self.lcd.display(img)
                            time.sleep(3)
                            tmp_num = tmp_num + 1
                            if tmp_num >= self.face_num:
                                return
                    break 
            Draw_Prompt_Line('按S1键添加人脸数据', 4, 5, img)
            a = self.lcd.display(img)
            gc.collect()     
            
    def add_face(self):
        if getattr(self, 'face_source', 0) == 1:
            raise RuntimeError('built-in face database is read-only')
        # self.clear_data()
        self.flag_add = 1
        sequence = self._face_press_sequence
        pressed = sequence != self._face_press_handled
        self._face_press_handled = sequence
        img = self.sensor.snapshot()
        self.clock.tick()
        code = self.kpu.run_yolo2(self.task_fd, img)
        
        if code:
            for i in code:
                gc.collect()
                # 1、Cut face and resize to 128x128
                a = img.draw_rectangle(i.rect())
                face_cut = img.cut(i.x(), i.y(), i.w(), i.h())
                face_cut_128 = face_cut.resize(128, 128)
                a = face_cut_128.pix_to_ai()
                # a = img.draw_image(face_cut_128, (0,0))
                # 2、Landmark for face 5 points
                fmap = self.kpu.forward(self.task_ld, face_cut_128)
                plist = fmap[:]
                le = (i.x() + int(plist[0] * i.w() - 10), i.y() + int(plist[1] * i.h()))
                re = (i.x() + int(plist[2] * i.w()), i.y() + int(plist[3] * i.h()))
                nose = (i.x() + int(plist[4] * i.w()), i.y() + int(plist[5] * i.h()))
                lm = (i.x() + int(plist[6] * i.w()), i.y() + int(plist[7] * i.h()))
                rm = (i.x() + int(plist[8] * i.w()), i.y() + int(plist[9] * i.h()))
                a = img.draw_circle(le[0], le[1], 4)
                a = img.draw_circle(re[0], re[1], 4)
                a = img.draw_circle(nose[0], nose[1], 4)
                a = img.draw_circle(lm[0], lm[1], 4)
                a = img.draw_circle(rm[0], rm[1], 4)
                # 3、align face to standard position
                src_point = [le, re, nose, lm, rm]
                T = image.get_affine_transform(src_point, self.dst_point)
                a = image.warp_affine_ai(img, self.img_face, T)
                del T
                a = self.img_face.ai_to_pix()
                # a = img.draw_image(img_face, (128,0))
                del (face_cut_128)
                # 4、calculate face feature vector
                fmap = self.kpu.forward(self.task_fe, self.img_face)
                feature = self.kpu.face_encode(fmap[:])
                registered = any(self.kpu.face_compare(record, feature) > self.accuracy
                                 for record in self.record_ftrs)
                status_y = Draw_Prompt_Line('按S1键添加人脸数据', 4, 5, img)
                # 5、人脸数据存入库中
                if not registered and pressed:
                    self.save_data(feature)
                    self.record_ftr = feature
                    self.record_ftrs.append(self.record_ftr)
                    registered = True
                    Draw_CJK_String('已标注', 4, status_y, img, color=PROMPT_TEXT_COLOR, outline_width=1)
                    self.lcd.display(img)
                    self.tmp_num = self.tmp_num + 1
                    if self.tmp_num >= self.face_num:
                        self.flag_add = 2
                    return
                Draw_CJK_String('已标注' if registered else '未标注', 4, status_y, img,
                                color=PROMPT_TEXT_COLOR, outline_width=1)
                break 
        else:
            status_y = Draw_Prompt_Line('按S1键添加人脸数据', 4, 5, img)
            Draw_CJK_String('检测中', 4, status_y, img, color=PROMPT_TEXT_COLOR, outline_width=1)
        a = self.lcd.display(img)
        gc.collect()     

    def face_recognize(self, confirm=None):
        img = self.sensor.snapshot()
        self.clock.tick()
        code = self.kpu.run_yolo2(self.task_fd, img)
        result_status = FACE_RESULT_NO_FACE
        face_id = None
        max_score = None
        face_source = None
        self.result_source = None
        if code:
            for i in code:
                gc.collect()
                # 1、Cut face and resize to 128x128
                a = img.draw_rectangle(i.rect())
                face_cut = img.cut(i.x(), i.y(), i.w(), i.h())
                face_cut_128 = face_cut.resize(128, 128)
                a = face_cut_128.pix_to_ai()
                # a = img.draw_image(face_cut_128, (0,0))
                # 2、Landmark for face 5 points
                fmap = self.kpu.forward(self.task_ld, face_cut_128)
                plist = fmap[:]
                le = (i.x() + int(plist[0] * i.w() - 10), i.y() + int(plist[1] * i.h()))
                re = (i.x() + int(plist[2] * i.w()), i.y() + int(plist[3] * i.h()))
                nose = (i.x() + int(plist[4] * i.w()), i.y() + int(plist[5] * i.h()))
                lm = (i.x() + int(plist[6] * i.w()), i.y() + int(plist[7] * i.h()))
                rm = (i.x() + int(plist[8] * i.w()), i.y() + int(plist[9] * i.h()))
                a = img.draw_circle(le[0], le[1], 4)
                a = img.draw_circle(re[0], re[1], 4)
                a = img.draw_circle(nose[0], nose[1], 4)
                a = img.draw_circle(lm[0], lm[1], 4)
                a = img.draw_circle(rm[0], rm[1], 4)
                # 3、align face to standard position
                src_point = [le, re, nose, lm, rm]
                T = image.get_affine_transform(src_point, self.dst_point)
                a = image.warp_affine_ai(img, self.img_face, T)
                del T
                a = self.img_face.ai_to_pix()
                # a = img.draw_image(img_face, (128,0))
                del (face_cut_128)
                # 4、calculate face feature vector
                fmap = self.kpu.forward(self.task_fe, self.img_face)
                feature = self.kpu.face_encode(fmap[:])
                # Compare only the selected database. The built-in database is
                # shared and read-only; user records stay in the selected
                # workspace.
                max_score = 0
                index = None
                records = self.record_ftrs if self.face_source == FACE_DATA_USER else self.builtin_ftrs
                for record_index in range(len(records)):
                    score = self.kpu.face_compare(records[record_index], feature)
                    if index is None or max_score < score:
                        max_score = score
                        index = record_index
                if max_score > self.accuracy:  # 最大相似度值大于给定阈值
                    result_status = FACE_RESULT_REGISTERED
                    face_id = index
                    face_source = self.face_source
                    self.result_source = self.face_source
                else:
                    result_status = FACE_RESULT_UNREGISTERED
                    face_source = None
                break 
            # fps = self.clock.fps()
            # print("%2.1f fps" % fps)
        # Keep the match decision based on the original score. The displayed
        # and transmitted value share the same bounded integer percentage.
        if max_score is not None:
            max_score = max(0, min(100, int(max_score)))
        if confirm is not None:
            stable = confirm(result_status, face_id, max_score, source=self.result_source)
            if stable is None:
                Draw_Prompt_Line('检测中', 4, 5, img)
                self.lcd.display(img)
                gc.collect()
                return None
            result_status, face_id, max_score = stable
        if result_status == FACE_RESULT_REGISTERED:
            if self.face_source == FACE_DATA_BUILTIN and face_id < len(BUILTIN_FACE_NAMES):
                identity = BUILTIN_FACE_NAMES[face_id]
            else:
                identity = 'ID:%d' % face_id
            status_text = '已标注，%s 相似度：%.1f%%' % (identity, max_score)
        elif result_status == FACE_RESULT_UNREGISTERED:
            status_text = '未标注 相似度：%.1f%%' % max_score
        else:
            status_text = '检测中'
        Draw_Prompt_Line(status_text, 4, 5, img)
        a = self.lcd.display(img)
        gc.collect()    
        return result_status, face_id, max_score

    def change_camera(self):
        try:
            self.sensor.reset(freq=24000000)
            self.sensor.set_pixformat(self.sensor.RGB565)
            self.sensor.set_framesize(self.sensor.QVGA)
         
        except Exception as e:
            print("[camera init]", e)
            raise
        
        # if(choice==1 and self.sensor.get_id()==0x2642):
        #     self.sensor.set_vflip(1)
        #     self.sensor.set_hmirror(1)
        
        self.sensor.skip_frames(30)
        self.sensor.run(1)

    #保存数据
    def save_data(self, record_ftr):
        if self.record_path == '/flash/xcard_face_creative.txt':
            records = self.record_ftrs + [record_ftr]
            if len(records) >= self.face_num:
                from xcard_record_store import replace_records
                replace_records(self.record_path, records)
            return
        with open(self.record_path, "a") as f:
            f.write(str(record_ftr))
            f.write("\n")
            f.close()

    #载入数据
    def load_data(self):
        if(self.feature_file_exits):
            path = self.record_path
            if path == '/flash/xcard_face_creative.txt':
                from xcard_record_store import active_path
                path = active_path(path)
            with open(path, "rb") as f:
                while(1):
                    line = f.readline()
                    if not line:
                        break
                    self.record_ftrs.append(eval(line))
                    time.sleep_ms(5)
                f.close()

    def load_builtin_data(self):
        """Load the one optional, read-only built-in identity database.

        The default XCard filesystem includes the built-in records. A missing
        file means an empty database and never falls back to user records.
        """
        try:
            f = open(BUILTIN_FACE_RECORD_PATH, "r")
        except OSError as error:
            if error.args and error.args[0] == 2:
                self.builtin_ftrs = []
                return
            raise
        try:
            while True:
                line = f.readline()
                if not line:
                    break
                if len(self.builtin_ftrs) >= 256:
                    raise ValueError('built-in face database exceeds the 256-record limit')
                self.builtin_ftrs.append(eval(line))
                time.sleep_ms(5)
        finally:
            f.close()

    #初始化数据
    def init_data(self):
        import os
        self.feature_file_exits = 0
        path = self.record_path
        if path == '/flash/xcard_face_creative.txt':
            from xcard_record_store import active_path
            path = active_path(path)
        for v in os.listdir('/flash'):
            if v == path.rsplit('/', 1)[-1]:
                self.feature_file_exits = 1
    
        if(self.feature_file_exits==0):
            with open(self.record_path, "w") as f:
                f.close()

    #清空数据
    def clear_data(self):
        if getattr(self, 'face_source', 0) == 1:
            raise RuntimeError('built-in face database is read-only')
        if self.record_path != '/flash/xcard_face_creative.txt':
            with open(self.record_path, "w") as f:
                f.close()
        self.record_ftr = []
        self.record_ftrs = []
        time.sleep_ms(5)

    def _face_button_irq(self, pin):
        if getattr(self, 'flag_add', 0) != 1:
            return
        now = time.ticks_ms()
        if self._face_press_last_ms is None or time.ticks_diff(now, self._face_press_last_ms) >= 200:
            self._face_press_last_ms = now
            self._face_press_sequence = (self._face_press_sequence + 1) & 255

    def __del__(self):
        failed = False
        if getattr(self, '_face_irq_registered', False):
            self._face_irq_registered = False
            self.flag_add = 0
            try:
                self.key.disirq()
                self.key.irq(handler=None)
                self.key.disirq()
                self._face_irq_callback = None
            except Exception as e:
                print('[face button release]', e)
                failed = True
        for name in ("task_fe", "task_ld", "task_fd"):
            task = getattr(self, name, None)
            if task is not None:
                setattr(self, name, None)
                try:
                    self.kpu.deinit(task)
                except Exception as e:
                    print("[face release]", name, e)
                    failed = True
        if failed:
            raise RuntimeError("face model release failed")

            
