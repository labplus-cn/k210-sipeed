import time
import machine
from machine import UART
from Maix import utils
import KPU as kpu
import sensor, lcd, image
from board import button, LED
from display import *
# from modules import ws2812
import gc
from fpioa_manager import fm
from self_learning_classifier import *
from face_recognization import *
from cnn_mnist import CNN_MNIST
from yolo_detect import *
from face_detect import *
from color import *
from qrcode import *
from track import *
from kpu_kmodel import BUILTIN_MODEL_ADDR, KPU_KMODEL

utils.gc_heap_size(0x60000) 
""" 
-------------------------------------------------------------------------------------------------------
盛思OWL初始化
-------------------------------------------------------------------------------------------------------
"""
DEFAULT_MODE = 1
OBJECT_RECOGNIZATION_MODE = 3 #
FACE_DETECTION_MODE = 4
FACE_RECOGNIZATION_MODE = 5
SELF_LEARNING_CLASSIFIER_MODE = 6 #
COLOE_MODE = 7
QRCODE_MODE = 8
TRACK_MODE= 12 #色块识别
COLOR_STATISTICS_MODE=13 # 颜色的统计信息
COLOR_EXTRACTO_MODE=14 # LAB颜色提取器
APRILTAG_MODE=15
KPU_MODEL_MODE = 11 # 水果分拣内置模型，KPU 分类识别
CNN_MNIST_MODE = 17
FACTORY_MODE = 99
# Old road-sign, custom-YOLO, and recording commands are not provided by the
# XCard camera firmware. Mode 11 uses the built-in model at 0xC50000.
UNSUPPORTED_MODE_IDS = (2, 10, 16, 20)
BUILTIN_TARGET_MODEL_ADDR = BUILTIN_MODEL_ADDR
SLC_WORKSPACE_MARKER = 0xC7
SLC_WORKSPACE_OFFLINE = 1
SLC_WORKSPACE_CREATIVE = 2

class AICamera(object):
    class K210:
        def __init__(self):
            '''k210模式及默认值'''
            self.cmd = []
            self.mode = DEFAULT_MODE
            self.sensor_choice = 1
            self.flag_mnist_recognize = 0
            self.flag_add = 0
            self.flag_fac_recognize = 0
            self.flag_yolo_recognize = 0
            self.flag_face_detection = 0
            self.flag_slc_recognize = 0
            self.flag_slc_add = 0
            self.slc_mode_name = ''
            self.slc_lode_mode_name = ''
            self.flag_slc_mode_save = 0
            self.flag_slc_mode_load = 0
            #
            self.flag_color_add = 0
            self.flag_color_recognize = 0
            #
            self.flag_qrcode_add = 0
            self.flag_qrcode_recognize = 0
            #
            self.flag_kpu_recognize = 0
            self.flag_track_recognize = 0
            self.flag_color_statistics_recognize = 0
            self.flag_color_ex_recognize = 0     
            #
            self.flag_apriltag_recognize = 0
            #工厂测试
            self.lcd_test = False
            self.sensor_test = False
            self.button_test = False
            self.light_test = False
            # self.sd_test = False

            #切换模式
            self.sw_lock = False
            
    def __init__(self):
        fm.register(11, fm.fpioa.UART2_TX, force=True)
        fm.register(10, fm.fpioa.UART2_RX, force=True)
        self.uart = UART(UART.UART2)
        self._uart_rx = bytearray()
        # self.uart.init(1152000, 8, None, 1, read_buf_len=128)
        self.uart.init(1152000, 8, None, read_buf_len=4096)
        time.sleep(0.1)
        self.lcd = lcd
        self.kpu = kpu
        self.sensor = sensor
        self.led = LED(25,False)
          
        self.lcd.init(freq=15000000, invert=1)
        self.lcd.rotation(2)
        try:
            background = image.Image('/flash/gansu.jpg', copy_to_fb=True)
            self.lcd.display(background)
            del background
        except Exception as e:
            self.lcd.clear(lcd.BLUE)
            self.lcd.draw_string(lcd.width()//2-100,lcd.height()//2-4, "labplus AI Camera XCard", lcd.WHITE, lcd.BLUE) 
            time.sleep(1)

        self.change_camera()

        # button
        self.btn_A = button(13,False)
        self.btn_B = button(12,False)
        self.btn_A_status = 0
        self.btn_B_status = 0
        time.sleep(0.1)

        # TF卡状态
        self.tf_status = 0
        self.tf_sn =  ''

        # k210 flag
        self.k210 = self.K210()
        self.slc = None
        self.yolo_detect = None
        self.face_detect = None
        self.fac= None
        self.color = None
        self.kpu_model = None
        self.track = None
        self.color_statistics=None
        self.color_ex=None
        self.apriltag=None
        self.qrcode = None

        # sensor config
        self._choice=1
        self._framesize=sensor.QVGA
        self._pixformat=sensor.RGB565
        self._w=320
        self._h=240
        self._vflip=1
        self._hmirror=1
        self._brightness=0
        self._contrast=0
        self._saturation=0
        self._gain=0
        self._whitebal=0
        self._freq=24000000
        self._dual_buff=False
      
        # 开始串口监听程序
        time.sleep(0.5)
        self.uart_listen()

    def CheckCode(self, tmp):
        ''' 校验和 取低8位'''
        sum = 0
        for i in range(len(tmp)):
            sum += tmp[i]
        return sum & 0xFF    

    def AI_Uart_CMD(self, data_type, cmd, cmd_type, cmd_data=[0, 0, 0, 0, 0, 0]):
        check_sum = 0
        CMD_TEMP = [0xBB, 0xAA, data_type, cmd, cmd_type]
        CMD_TEMP.extend(cmd_data)
        for i in range(6-len(cmd_data)):
            CMD_TEMP.append(0)
        for i in range(len(CMD_TEMP)):
            check_sum = check_sum+CMD_TEMP[i]
        
        CMD_TEMP.append(check_sum & 0xFF)
        self.uart.write(bytes(CMD_TEMP))
        del CMD_TEMP
        # self.print_x16(CMD_TEMP)
        
    def AI_Uart_CMD_String(self,cmd=0x00, cmd_type=0x00, cmd_data=[0x00], str_len=0, str_buf=''):
        # check_sum = 0
        CMD = [0xBB, 0xAA, 0x03, cmd, cmd_type]
        CMD.extend(cmd_data)
        for i in range(15-len(cmd_data)):
            CMD.append(0)
    
        # self.uart.write(bytes(CMD))
        str_temp = bytes(str_buf, 'utf-8')
        str_len = len(str_temp)

        CMD = bytes(CMD) + bytes([str_len]) + str_temp
        CMD += bytes([sum(CMD) & 0xff])
        self.uart.write(CMD)   

    def _send_qrcode_result(self, result_id, info):
        legacy = str([result_id, info])
        if len(legacy.encode('utf-8')) <= 255:
            self.AI_Uart_CMD_String(cmd=0x08, cmd_type=0x03, str_buf=legacy)
            return
        payload = info.encode('utf-8')
        if len(payload) > 4096:
            self.AI_Uart_CMD(0x01, 0x08, 0x03, [0xff])
            raise ValueError('QR result exceeds 4096 bytes')
        sequence = (getattr(self, '_qr_sequence', 0) + 1) & 0xff
        self._qr_sequence = sequence
        total = (len(payload) + 199) // 200
        result_id = 0xff if result_id is None else result_id
        for index in range(total):
            part = payload[index * 200:(index + 1) * 200]
            checksum = (sequence + index + total + result_id + sum(part)) & 0xff
            header = bytes([0xBB, 0xAA, 0x03, 0x08, 0x04,
                            sequence, index, total, result_id, checksum] + [0] * 10)
            frame = header + bytes([len(part)]) + part
            self.uart.write(frame + bytes([sum(frame) & 0xff]))
            if index + 1 < total:
                time.sleep_ms(50)

    def _send_color_statistics(self, result):
        if result is None or result[-1] is None:
            self.AI_Uart_CMD(0x01, 0x0d, 0x02, [0xff])
            return
        line = result[-1]
        text = str([line[i] for i in range(8)])
        self.AI_Uart_CMD_String(cmd=0x0d, cmd_type=0x02,
                                cmd_data=list(result[:15]), str_buf=text)
        # self.print_x16(CMD)
        # print('='*5)
    
    def print_x16(self,date):
        for i in range(len(date)):
            print('{:2x}'.format(date[i]),end=' ')
        print('')

    def _uart_read_pending(self):
        pending = self.uart.any()
        if pending:
            data = self.uart.read(pending)
            if data:
                self._uart_rx.extend(data)
                self._uart_rx_last_data_ms = time.ticks_ms()

    def _uart_find_header(self, start):
        buf = self._uart_rx
        while start + 1 < len(buf):
            if buf[start] == 0xAA and buf[start + 1] == 0xBB:
                return start
            start += 1
        # Keep a trailing 0xAA in case 0xBB arrives on the next poll.
        if start < len(buf) and buf[start] == 0xAA:
            return start
        return len(buf)

    def uart_handle(self):
        self._uart_read_pending()
        buf = self._uart_rx
        now = time.ticks_ms()
        last_data = getattr(self, '_uart_rx_last_data_ms', now)
        quarantine_started = getattr(self, '_uart_quarantine_started_ms', None)
        if quarantine_started is not None:
            # The residual bytes of a damaged frame have no trustworthy boundary.
            # Drop them until the link is quiet, with a cap for continuous traffic.
            self._uart_rx = bytearray()
            if (time.ticks_diff(now, last_data) >= 100
                    or time.ticks_diff(now, quarantine_started) >= 1000):
                self._uart_quarantine_started_ms = None
            return
        partial_started = getattr(self, '_uart_partial_started_ms', None)
        start = self._uart_find_header(0)
        while len(buf) - start >= 3:
            frame_type = buf[start + 2]
            if frame_type == 0x01:
                size = 14
            elif frame_type == 0x02:
                if len(buf) - start < 9:
                    if partial_started is None:
                        partial_started = now
                    if (time.ticks_diff(now, last_data) >= 1000
                            or time.ticks_diff(now, partial_started) >= 3000):
                        self._uart_rx = bytearray()
                        self._uart_partial_started_ms = None
                        self._uart_quarantine_started_ms = now
                        print('[UART] discarded incomplete frame')
                        return
                    break
                size = 10 + buf[start + 8]
            else:
                self._uart_rx = bytearray()
                self._uart_partial_started_ms = None
                self._uart_quarantine_started_ms = now
                print('[UART] discarded invalid frame')
                return

            end = start + size
            if end > len(buf):
                if partial_started is None:
                    partial_started = now
                if (time.ticks_diff(now, last_data) >= 1000
                        or time.ticks_diff(now, partial_started) >= 3000):
                    self._uart_rx = bytearray()
                    self._uart_partial_started_ms = None
                    self._uart_quarantine_started_ms = now
                    print('[UART] discarded incomplete frame')
                    return
                break
            if frame_type == 0x01 and self.CheckCode(buf[start:end - 1]) != buf[end - 1]:
                self._uart_rx = bytearray()
                self._uart_partial_started_ms = None
                self._uart_quarantine_started_ms = now
                print('[UART] discarded invalid frame')
                return
            if frame_type == 0x02 and ((self.CheckCode(buf[start:end - 1]) - buf[start + 8]) & 0xff) != buf[end - 1]:
                self._uart_rx = bytearray()
                self._uart_partial_started_ms = None
                self._uart_quarantine_started_ms = now
                print('[UART] discarded invalid frame')
                return
            try:
                self._process_uart_frame(buf[start:end])
            except Exception as e:
                # Exit errors already have an immediate reply in _process_uart_frame.
                if not (buf[start + 2] == 0x01 and buf[start + 3] == 0x01 and buf[start + 4] == 0xFE):
                    self._send_runtime_uart_error(getattr(self.k210, "mode", DEFAULT_MODE), e)
                print("[uart_handle]", e)
            start = self._uart_find_header(end)
            partial_started = None
        self._uart_rx = buf[start:]
        self._uart_partial_started_ms = partial_started

    def _process_uart_frame(self, cmd):
        if cmd[2] == 0x01 and cmd[3] == 0x01 and cmd[4] == 0xF9 and cmd[5] == 1:
            # Capability 1 is the canvas; reply without changing the active mode.
            self.AI_Uart_CMD(0x01, 0x01, 0xF9, [1, 0, cmd[6]])
            return
        if cmd[2] in (0x01, 0x02) and cmd[3] in UNSUPPORTED_MODE_IDS:
            mode = cmd[3]
            message = 'mode unavailable on XCard'
            is_init = ((cmd[2] == 0x01 and cmd[4] == 0x01)
                       or (cmd[2] == 0x02 and cmd[4] == 0x02))
            if is_init:
                self._last_init_mode = mode
                self._last_init_status = 0
                self._last_init_error = message
                self._send_uart_error(mode, 0, message)
                self.AI_Uart_CMD(0x01, 0x01, 0xFD, [mode, 0])
            else:
                self._send_runtime_uart_error(0, message)
            return
        if cmd[3] == DEFAULT_MODE and cmd[4] == 0xFA:
            if cmd[2] == 0x01 and cmd[5] == 0x01:
                # Reject before releasing the active recognition object.
                self._last_init_mode = DEFAULT_MODE
                self._last_init_status = 0
                self._last_init_error = 'Canvas unavailable on XCard'
                self.AI_Uart_CMD(0x01, 0x01, 0xFD, [DEFAULT_MODE, 0])
                return
            if (cmd[2] == 0x01 and cmd[5] == 0x02) or cmd[2] == 0x02:
                # Mode 0 denotes a control error, not a failed recognition result.
                self._send_runtime_uart_error(0, 'Canvas unavailable on XCard')
                return
        if cmd[2] == 0x01 and cmd[3] == 0x01 and cmd[4] == 0xFC:
            mode, nonce = cmd[5], cmd[6]
            if mode == 0:
                # Mode 0 is reserved for checking protocol support.
                self.AI_Uart_CMD(0x01, 0x01, 0xFD, [mode, 1, nonce])
                return
            status = getattr(self, "_last_init_status", 0) if getattr(self, "_last_init_mode", None) == mode else 0
            if status != 1:
                message = getattr(self, "_last_init_error", None) or "mode initialization failed"
                self._send_uart_error(mode, nonce, message)
            self.AI_Uart_CMD(0x01, 0x01, 0xFD, [mode, status, nonce])
            return
        if cmd[2] == 0x01 and cmd[3] == 0x01 and cmd[4] == 0xFE:
            self._last_init_mode = None
            self._last_init_status = 0
            self._last_init_error = None
            try:
                return self.process_cmd(cmd)
            except Exception as e:
                self._send_uart_error(cmd[5], 0, e)
                raise
        # Only commands that actually initialize a mode are acknowledged.
        mode = None
        if cmd[2] == 0x01:
            if cmd[3] == 0x01 and cmd[4] == FACTORY_MODE and cmd[5] == 0x01:
                mode = FACTORY_MODE
            elif cmd[4] == 0x01 and cmd[3] in (CNN_MNIST_MODE, OBJECT_RECOGNIZATION_MODE, FACE_DETECTION_MODE,
                    FACE_RECOGNIZATION_MODE, SELF_LEARNING_CLASSIFIER_MODE, COLOE_MODE, QRCODE_MODE,
                    TRACK_MODE, COLOR_STATISTICS_MODE, COLOR_EXTRACTO_MODE, APRILTAG_MODE):
                mode = cmd[3]
        elif cmd[2] == 0x02 and cmd[4] == 0x02 and cmd[3] == KPU_MODEL_MODE:
            mode = KPU_MODEL_MODE
        if mode is None:
            return self.process_cmd(cmd)

        try:
            # Direct initialization and repeated initialization must obey the same
            # cleanup rules as an explicit FE switch, before the new model loads.
            self._release_mode_objects()
            gc.collect()
            self.k210 = self.K210()
            self.process_cmd(cmd)
            name = self._MODE_OBJECTS.get(mode)
            if name is not None and getattr(self, name, None) is None:
                raise RuntimeError("mode object missing")
            self._last_init_mode = mode
            self._last_init_status = 1
            self._last_init_error = None
            self.AI_Uart_CMD(0x01, 0x01, 0xFD, [mode, 1])
        except Exception as e:
            print("[mode init]", mode, e)
            if str(e) == "KPU_RELEASE_FAILED":
                self._mode_release_failed = True
            try:
                self._release_mode_objects()
            except Exception as release_error:
                print("[mode init cleanup]", release_error)
            gc.collect()
            self.k210 = self.K210()
            self._last_init_mode = mode
            self._last_init_status = 0
            self._last_init_error = str(e)
            self.AI_Uart_CMD(0x01, 0x01, 0xFD, [mode, 0])

    def _send_uart_error(self, mode, nonce, message):
        try:
            text = str(message)
            encoded = text.encode("utf-8")[:180]
            text = encoded.decode("utf-8", "ignore")
            self.AI_Uart_CMD_String(0x01, 0xFB, [mode, nonce], str_buf=text)
        except Exception as e:
            print("[UART error report]", e)

    def _send_runtime_uart_error(self, mode, message):
        text = str(message) or type(message).__name__
        now = time.ticks_ms()
        previous = getattr(self, "_last_runtime_uart_error", None)
        if previous is not None and previous[0] == (mode, text) and time.ticks_diff(now, previous[1]) < 1000:
            return False
        self._last_runtime_uart_error = ((mode, text), now)
        self._send_uart_error(mode, 0, text)
        return True

    @staticmethod
    def _workspace_path(cmd, feature):
        if cmd[10] != SLC_WORKSPACE_MARKER:
            return None
        if cmd[11] == SLC_WORKSPACE_OFFLINE:
            workspace = 'offline'
        elif cmd[11] == SLC_WORKSPACE_CREATIVE:
            workspace = 'creative'
        else:
            raise ValueError('invalid data workspace')
        if feature == 'slc':
            return '/flash/xcard_slc_' + workspace + '.classifier'
        if feature not in ('face', 'color', 'qrcode'):
            raise ValueError('invalid workspace feature')
        return '/flash/xcard_' + feature + '_' + workspace + '.txt'

    @staticmethod
    def _reject_workspace_legacy_path(name):
        basename = name.replace('\\', '/').split('/')[-1]
        for workspace in ('offline', 'creative'):
            for feature in ('face', 'color', 'qrcode'):
                if basename == 'xcard_' + feature + '_' + workspace + '.txt':
                    raise ValueError('reserved workspace path')
            if basename == 'xcard_slc_' + workspace + '.classifier':
                raise ValueError('reserved workspace path')

    def process_cmd(self,cmd):
        CMD = cmd
        if(len(CMD)>0):
            if(CMD[2]==0x01):
                if(CMD[3]==0x01 and CMD[4]==0x00):
                    self.AI_Uart_CMD(0x01,0x01,0x00)
                elif(CMD[3]==0x01 and CMD[4]==0x01):
                    self.AI_Uart_CMD(0x01,0x01,0x01)
                    time.sleep_ms(200)
                elif(CMD[3]==0x01 and CMD[4]==0xFF):
                    self.reset()
                elif(CMD[3]==0x01 and CMD[4]==0xFE):
                    print("$$$")
                    self.switcherMode(CMD[5])
                elif(CMD[3]==0x01 and CMD[4]==0xFA and CMD[5]==0x03):
                    # RGB is an unsupported control command, not a failure of
                    # the recognition mode that happens to be running.
                    self._send_runtime_uart_error(0, 'RGB LED unavailable on this hardware')
                elif(CMD[3]==0x01 and CMD[4]==0xFA and CMD[5]==0x04):
                    if(CMD[6]==1):
                        self.led.on()
                    elif(CMD[6]==0):
                        self.led.off()                    
                elif(CMD[3]==0x01 and CMD[4]==99 and CMD[5]==0x01):
                    self.k210.mode = FACTORY_MODE
                    if self.sd_test():
                        self.tf_status = 1
                    else:
                        self.tf_status = 0
                elif(CMD[3]==0x01 and CMD[4]==99 and CMD[5]==0x02):
                    self.k210.lcd_test = True
                elif(CMD[3]==0x01 and CMD[4]==99 and CMD[5]==0x03):
                    self.k210.sensor_test = True
                elif(CMD[3]==0x01 and CMD[4]==99 and CMD[5]==0x04):
                    self._send_runtime_uart_error(0, 'RGB LED unavailable on this hardware')
                elif(CMD[3]==0x01 and CMD[4]==99 and CMD[5]==0x05):
                    self.led_test()
                elif(CMD[3]==CNN_MNIST_MODE and CMD[4]==0x01):
                    self.k210.mode = CNN_MNIST_MODE
                    self.cnn_mnist = CNN_MNIST(sensor=self.sensor,kpu=self.kpu,lcd=self.lcd)
                elif(CMD[3]==CNN_MNIST_MODE and CMD[4]==0x02):
                    self.k210.flag_mnist_recognize = 1
                elif(CMD[3]==OBJECT_RECOGNIZATION_MODE and CMD[4]==0x01):
                    self.k210.mode = OBJECT_RECOGNIZATION_MODE
                    self.yolo_detect = YOLO_DETECT(sensor=self.sensor,kpu=self.kpu,lcd=self.lcd)
                elif(CMD[3]==OBJECT_RECOGNIZATION_MODE and CMD[4]==0x02):
                    self.k210.flag_yolo_recognize = 1
                elif(CMD[3]==FACE_DETECTION_MODE and CMD[4]==0x01):
                    self.k210.mode = FACE_DETECTION_MODE
                    self.face_detect = FACE_DETECT(sensor=self.sensor,kpu=self.kpu,lcd=self.lcd)
                elif(CMD[3]==FACE_DETECTION_MODE and CMD[4]==0x02):
                    self.k210.flag_face_detection = 1
                elif(CMD[3]==FACE_RECOGNIZATION_MODE and CMD[4]==0x01):
                    self.k210.mode = FACE_RECOGNIZATION_MODE
                    _choice=CMD[7]
                    _face_num=CMD[5]
                    _accuracy=CMD[6]
                    record_path = self._workspace_path(CMD, 'face')
                    self.fac=Face_recognization(sensor=self.sensor, kpu=self.kpu, lcd=self.lcd, face_num=_face_num, accuracy=_accuracy, record_path=record_path)
                elif(CMD[3]==0x05 and CMD[4]==0x02):
                    self.k210.flag_add = 0
                    self.k210.flag_fac_recognize = 0
                    self.fac.flag_add = 0
                    self.fac.clear_data()
                    self.fac.tmp_num = 0
                    self.k210.flag_add = 1
                elif(CMD[3]==0x05 and CMD[4]==0x03):
                    if(self.fac.flag_add!=1):
                        self.k210.flag_add = 0
                        self.k210.flag_fac_recognize = 1
                elif(CMD[3]==SELF_LEARNING_CLASSIFIER_MODE and CMD[4]==0x01):
                    self.k210.mode = SELF_LEARNING_CLASSIFIER_MODE
                    _choice=CMD[7];_class_num=CMD[5];_sample_num=CMD[6]
                    # Older hosts leave the marker empty and retain the historical threshold.
                    _threshold = CMD[8] / 10 if CMD[9] == 0xA5 else 6
                    storage_path = self._workspace_path(CMD, 'slc')
                    if storage_path is not None:
                        if _class_num != 2:
                            raise ValueError('workspace classifier requires two classes')
                    self.slc=Self_learning_classifier(sensor=self.sensor, kpu=self.kpu, lcd=self.lcd, class_num=_class_num, sample_num=_sample_num, threshold=_threshold, storage_path=storage_path)
                elif(CMD[3]==SELF_LEARNING_CLASSIFIER_MODE and CMD[4]==0x02):
                    if(self.slc!=None):
                        if self.k210.flag_slc_mode_load:
                            raise RuntimeError('classifier operation pending')
                        self.slc.start_new_training()
                        self.k210.flag_slc_recognize = 0
                elif(CMD[3]==SELF_LEARNING_CLASSIFIER_MODE and CMD[4]==0x03):
                    if(self.slc!=None):
                        if(self.slc.flag_add_class==0 and self.slc.flag_add_sample==0 and self.slc.flag_train==0 and self.k210.flag_slc_mode_load==0):
                            self.k210.flag_slc_recognize = 1
                elif(CMD[3]==COLOE_MODE and CMD[4]==0x01):
                    self.k210.mode = COLOE_MODE
                    record_path = self._workspace_path(CMD, 'color')
                    self.color = Color(sensor=self.sensor,lcd=self.lcd,record_path=record_path)
                elif(CMD[3]==COLOE_MODE and CMD[4]==0x02):
                    self.color.flag_add = 0
                    self.k210.flag_color_recognize = 0
                    self.color.clear_data()
                    self.k210.flag_color_add = CMD[5]
                    self.color.flag_add = 1
                elif(CMD[3]==COLOE_MODE and CMD[4]==0x03):
                    if(self.color.flag_add==0):
                        self.k210.flag_color_recognize = 1
                elif(CMD[3]==QRCODE_MODE and CMD[4]==0x01):
                    self.k210.mode = QRCODE_MODE
                    record_path = self._workspace_path(CMD, 'qrcode')
                    self.qrcode = QRCode(sensor=self.sensor,lcd=self.lcd,record_path=record_path)
                elif(CMD[3]==QRCODE_MODE and CMD[4]==0x02):
                    self.qrcode.flag_add = 0
                    self.k210.flag_qrcode_recognize = 0
                    self.qrcode.clear_data()
                    self.k210.flag_qrcode_add = CMD[5]
                    self.qrcode.flag_add = 1
                elif(CMD[3]==QRCODE_MODE and CMD[4]==0x03):
                    if(self.qrcode.flag_add==0):
                        self.k210.flag_qrcode_recognize = 1
                elif(CMD[3]==KPU_MODEL_MODE and CMD[4]==0x03 and self.kpu_model!=None):
                    self.k210.flag_kpu_recognize = 1
                elif(CMD[3]==TRACK_MODE and CMD[4]==0x01):
                    self.change_camera(_framesize=self._framesize,_pixformat=self._pixformat,_w=self._w,_h=self._h,_vflip=self._vflip,_hmirror=self._hmirror,_brightness=self._brightness,_contrast=self._contrast,_saturation=self._saturation,_gain=self._gain,_whitebal=self._whitebal,_freq=self._freq,_dual_buff=bool(self._dual_buff))
                    self.track = Track(lcd=self.lcd,sensor=self.sensor)
                    self.k210.mode = TRACK_MODE
                elif(CMD[3]==TRACK_MODE and CMD[4]==0x02 and self.track!=None):
                    self.k210.flag_track_recognize = 1
                elif(CMD[3]==COLOR_STATISTICS_MODE and CMD[4]==0x01):
                    self.k210.mode = COLOR_STATISTICS_MODE
                    if(int(CMD[5])==1):
                        self.change_camera(_framesize=sensor.QQVGA,_pixformat=sensor.GRAYSCALE,_w=160,_h=120,_freq=24000000,_dual_buff=True)
                    else:
                        self.change_camera(_framesize=sensor.QQVGA,_pixformat=sensor.GRAYSCALE,_vflip=0,_hmirror=0,_w=160,_h=120,_freq=24000000,_dual_buff=True)
                    self.color_statistics = Color_Statistics(lcd=self.lcd,sensor=self.sensor)  
                elif(CMD[3]==COLOR_STATISTICS_MODE and CMD[4]==0x02 and self.color_statistics!=None ):
                    self.k210.flag_color_statistics_recognize = 1                               
                elif(CMD[3]==COLOR_STATISTICS_MODE and CMD[4]==0x03):
                    self.color_statistics.set_up_img_binary(int(CMD[5]),int(CMD[6]))             
                elif(CMD[3]==COLOR_STATISTICS_MODE and CMD[4]==0x04):
                    self.color_statistics.set_up_line_binary(int(CMD[5]),int(CMD[6]))       
                elif(CMD[3]==COLOR_EXTRACTO_MODE and CMD[4]==0x01):
                    self.k210.mode = COLOR_EXTRACTO_MODE
                    if(int(CMD[5])==1):
                        self.change_camera(_framesize=sensor.QQVGA,_pixformat=sensor.RGB565,_w=160,_h=120,_freq=24000000,_dual_buff=True,_whitebal=False)
                    else:
                        self.change_camera(_framesize=sensor.QQVGA,_pixformat=sensor.RGB565,_vflip=0,_hmirror=0,_w=160,_h=120,_freq=24000000,_dual_buff=True,_brightness=-1,_whitebal=False)
                    self.color_ex = Color_Extractor(lcd=self.lcd,sensor=self.sensor)  
                elif(CMD[3]==COLOR_EXTRACTO_MODE and CMD[4]==0x02 and self.color_ex!=None ):
                    self.k210.flag_color_ex_recognize = 1                  
                elif(CMD[3]==APRILTAG_MODE and CMD[4]==0x01):
                    self.k210.mode = APRILTAG_MODE
                    if(int(CMD[5])==1):
                        self.change_camera(_framesize=sensor.QQVGA,_pixformat=sensor.RGB565,_w=160,_h=120,_freq=24000000,_dual_buff=True,_whitebal=False)
                    else:
                        self.change_camera(_framesize=sensor.QQVGA,_pixformat=sensor.RGB565,_vflip=0,_hmirror=0,_w=160,_h=120,_freq=24000000,_dual_buff=True,_whitebal=False)
                    self.apriltag = Apriltag(lcd=self.lcd,sensor=self.sensor)  
                elif(CMD[3]==APRILTAG_MODE and CMD[4]==0x02 and self.apriltag!=None ):
                    self.k210.flag_apriltag_recognize = 1                  
                elif(CMD[3]==APRILTAG_MODE and CMD[4]==0x03):
                    self.apriltag.set_families(int(CMD[5]))     
            elif(CMD[2]==0x02):
                if(CMD[3]==KPU_MODEL_MODE and CMD[4]==0x02):
                    str_temp = bytes(CMD[9:-1])
                    data = str(str_temp.decode('UTF-8','ignore')).split('|')
                    if len(data) != 3:
                        raise ValueError('invalid built-in KPU model parameters')
                    try:
                        requested_model_addr = int(data[0], 0)
                    except ValueError:
                        requested_model_addr = int(data[0], 10)
                    if requested_model_addr != BUILTIN_TARGET_MODEL_ADDR:
                        raise ValueError('XCard KPU mode requires built-in model 0xC50000')
                    width, height = int(data[1]), int(data[2])
                    if not (1 <= width <= 320 and 1 <= height <= 240):
                        raise ValueError('invalid built-in KPU model window')
                    print('[KPU built-in model] fruit sorting at 0xC50000')
                    self.k210.mode = KPU_MODEL_MODE
                    self.kpu_model = KPU_KMODEL(
                        sensor=self.sensor, kpu=self.kpu, lcd=self.lcd,
                        width=width, height=height,
                    )
                elif(CMD[3]==SELF_LEARNING_CLASSIFIER_MODE and CMD[4]==0x04):
                    str_temp = bytes(CMD[9:-1])
                    mode_name = str(str_temp.decode('UTF-8','ignore'))
                    if self.slc.storage_path is None:
                        self._reject_workspace_legacy_path(mode_name)
                    self.k210.slc_mode_name = self.slc.storage_path or mode_name
                    self.k210.flag_slc_mode_save = 1
                elif(CMD[3]==SELF_LEARNING_CLASSIFIER_MODE and CMD[4]==0x05):
                    str_temp = bytes(CMD[9:-1])
                    mode_name = str(str_temp.decode('UTF-8','ignore'))
                    if self.slc.storage_path is None:
                        self._reject_workspace_legacy_path(mode_name)
                    self.k210.slc_lode_mode_name = self.slc.storage_path or mode_name
                    self.k210.flag_slc_mode_load = 1
                elif(CMD[3]==TRACK_MODE and CMD[4]==0x03):
                    time.sleep(0.05)
                    str_temp = bytes(CMD[9:-1])
                    _str = str(str_temp.decode('UTF-8','ignore'))
                    data = _str.split("|")
                    _list = []
                    for i in range(int(CMD[5])):
                        _data = [int(data[6*i]),int(data[6*i+1]),int(data[6*i+2]),int(data[6*i+3]),int(data[6*i+4]),int(data[6*i+5])]
                        _list.append(_data)
                    self.track.set_up(_list,int(data[-1]))
                elif(CMD[3]==0x64 and CMD[4]==0x01):
                    str_temp = bytes(CMD[9:-1])
                    _str = str(str_temp.decode('UTF-8','ignore'))
                    data = _str.split("|")
                    try:
                        if len(data) != 13:
                            raise ValueError('invalid sensor configuration')
                        values = [int({'True': '1', 'False': '0'}.get(value, value)) for value in data]
                        freq, dual = values[11], values[12]
                        # Old K210 Blockly programs reversed these two values.
                        if freq in (0, 1) and dual > 1:
                            freq, dual = dual, freq
                        if freq <= 1 or freq > 0x7fffffff:
                            raise ValueError('invalid sensor frequency')
                        if dual not in (0, 1):
                            raise ValueError('invalid dual buffer setting')
                        if dual:
                            raise ValueError('dual buffer unavailable on XCard')
                        framesize = {1: sensor.QVGA, 2: sensor.QQVGA,
                                     3: sensor.QQQVGA, 4: sensor.QQQQVGA}.get(values[0], sensor.QVGA)
                        pixformat = {1: sensor.RGB565, 2: sensor.GRAYSCALE}.get(values[1], self._pixformat)
                    except (ValueError, TypeError) as e:
                        self._send_runtime_uart_error(0, str(e))
                        return
                    self._choice = CMD[5]
                    self._framesize, self._pixformat = framesize, pixformat
                    (self._hmirror, self._vflip, self._brightness, self._contrast,
                     self._saturation, self._gain, self._whitebal, self._w, self._h) = values[2:11]
                    self._freq, self._dual_buff = freq, dual
                elif(CMD[3]==FACTORY_MODE and CMD[4]==0x01):
                    str_temp = bytes(CMD[9:-1])
                    _str = str(str_temp.decode('UTF-8','ignore'))
                    sn = eval(_str)[0]
                    self.sn_write(sn)
                    
    def uart_listen(self):
        num = 0
        while True:
            gc.collect()
            time.sleep_ms(5)
          
            try:
                self.uart_handle()
            except Exception as e:
                if self._send_runtime_uart_error(getattr(self.k210, "mode", DEFAULT_MODE), e):
                    print(str(e))
                    print("==uart_handle==")

            try:
                if(self.k210.mode==DEFAULT_MODE):
                    pass
                elif(self.k210.mode==COLOR_STATISTICS_MODE and self.color_statistics!=None):
                    if(self.k210.flag_color_statistics_recognize):
                        time.sleep_ms(10)
                        tmp =  self.color_statistics.recognize()
                        self._send_color_statistics(tmp)
                        # self.k210.flag_color_statistics_recognize = 0
                elif(self.k210.mode==CNN_MNIST_MODE and self.cnn_mnist!=None):
                    if self.k210.flag_mnist_recognize:
                        try:
                            digit, score = self.cnn_mnist.recognize()
                        except Exception:
                            self.cnn_mnist.candidate = None
                            self.cnn_mnist.confirm_count = 0
                            self.AI_Uart_CMD(0x01, CNN_MNIST_MODE, 0x02, [0xff])
                            raise
                        if digit is None:
                            self.AI_Uart_CMD(0x01, CNN_MNIST_MODE, 0x02, [0xff])
                        else:
                            self.AI_Uart_CMD(0x01, CNN_MNIST_MODE, 0x02, [digit, score])
                elif(self.k210.mode==OBJECT_RECOGNIZATION_MODE and self.yolo_detect!=None):
                    if(self.k210.flag_yolo_recognize):
                        time.sleep_ms(10)
                        tmp = self.yolo_detect.recognize()
                        if(tmp==None or tmp[0]==None):
                            self.AI_Uart_CMD(0x01,0x03,0x02,cmd_data=[0xff])
                        else:
                            classid,value,objnum = tmp
                            self.AI_Uart_CMD(0x01,0x03,0x02,cmd_data=[classid,value,objnum])
                        # self.k210.flag_yolo_recognize = 0
                elif(self.k210.mode==KPU_MODEL_MODE and self.kpu_model!=None):
                    if(self.k210.flag_kpu_recognize):
                        result = self.kpu_model.recognize()
                        if result is None or result[0] is None:
                            self.AI_Uart_CMD(0x01, KPU_MODEL_MODE, 0x03, cmd_data=[0xff])
                        else:
                            model_id, score = result
                            self.AI_Uart_CMD(0x01, KPU_MODEL_MODE, 0x03,
                                             cmd_data=[model_id, score])
                elif(self.k210.mode==FACE_DETECTION_MODE):
                    if(self.k210.flag_face_detection):
                        time.sleep_ms(10)
                        tmp = self.face_detect.recognize()
                        if(tmp==None):
                            self.AI_Uart_CMD(0x01,0x04,0x02,cmd_data=[0xff])
                        elif(tmp[0]==None):
                            self.AI_Uart_CMD(0x01,0x04,0x02,cmd_data=[0xff])
                        else:
                            face_num,value = tmp
                            self.AI_Uart_CMD(0x01,0x04,0x02,cmd_data=[face_num,value])
                        # self.k210.flag_face_detection = 0
                elif(self.k210.mode==FACE_RECOGNIZATION_MODE):
                    if(self.fac.flag_add==2):
                        self.k210.flag_add = 0
                    if(self.k210.flag_add):
                        self.fac.add_face()
                    if(self.k210.flag_fac_recognize):
                        time.sleep_ms(10)
                        result_status, face_id, similarity = self.fac.face_recognize()
                        if result_status == FACE_RESULT_NO_FACE:
                            result_data = [FACE_RESULT_NO_FACE]
                        elif result_status == FACE_RESULT_UNREGISTERED:
                            result_data = [FACE_RESULT_UNREGISTERED, int(similarity)]
                        elif result_status == FACE_RESULT_REGISTERED:
                            result_data = [FACE_RESULT_REGISTERED, int(face_id), int(similarity)]
                        else:
                            raise ValueError('invalid face recognition result status')
                        self.AI_Uart_CMD(0x01, 0x05, 0x03, cmd_data=result_data)
                        # self.k210.flag_fac_recognize = 0
                elif(self.k210.mode==SELF_LEARNING_CLASSIFIER_MODE):
                    if(self.k210.flag_slc_mode_load):
                        if(self.slc!=None):
                            if(self.slc.flag_add_class==0 and self.slc.flag_add_sample==0 and self.slc.flag_train==0 and self.k210.flag_slc_mode_save == 0):
                                self.k210.flag_slc_mode_load = 0
                                if not self.slc.load_classifier(self.k210.slc_lode_mode_name):
                                    raise OSError('classifier file not found')
                    if(self.slc.flag_add_class):
                        self.slc.add_class_img()
                    elif(self.slc.flag_add_sample):
                        self.slc.add_sample_img()
                    elif(self.slc.flag_train):
                        save_path = None
                        if self.slc.storage_path is None and self.k210.flag_slc_mode_save:
                            save_path = self.k210.slc_mode_name
                        self.k210.flag_slc_mode_save = 0
                        self.slc.train()
                        if save_path is not None:
                            self.slc.save_classifier(save_path)
                        elif self.slc.storage_path is not None:
                            self.AI_Uart_CMD(0x01, 0x06, 0x04, [1])
                    elif(self.k210.flag_slc_recognize):
                        tmp= self.slc.predict()
                        if(tmp==None):
                            self.AI_Uart_CMD(0x01,0x06,0x03,cmd_data=[0xff])
                        elif(tmp[0]==None):
                            self.AI_Uart_CMD(0x01,0x06,0x03,cmd_data=[0xff])
                        else:
                            id,value = tmp
                            self.AI_Uart_CMD(0x01,0x06,0x03,cmd_data=[id,int(value*10)])
                        # self.k210.flag_slc_recognize = 0
                elif(self.k210.mode==COLOE_MODE):
                    if(self.color.flag_add):
                        self.color.add_color(self.k210.flag_color_add)
                    elif(self.k210.flag_color_recognize):
                        id = self.color.recognize()
                        if(id==None):
                            self.AI_Uart_CMD(0x01,0x07,0x03,cmd_data=[0xff])
                        else:
                            self.AI_Uart_CMD(0x01,0x07,0x03,cmd_data=[id])
                        # self.k210.flag_color_recognize=0
                elif(self.k210.mode==QRCODE_MODE):
                    if(self.qrcode.flag_add):
                        self.qrcode.add_qrcode(self.k210.flag_qrcode_add)
                    elif(self.k210.flag_qrcode_recognize):
                        tmp = self.qrcode.recognize()
                        if(tmp==None):
                            self.AI_Uart_CMD(0x01,0x08,0x03,cmd_data=[0xff])
                        elif(tmp[1]==None):
                            self.AI_Uart_CMD(0x01,0x08,0x03,cmd_data=[0xff])
                        else:
                            id,info = tmp
                            self._send_qrcode_result(id, info)
                        # self.k210.flag_qrcode_recognize=0
                elif(self.k210.mode==TRACK_MODE and self.track!=None):
                    if(self.k210.flag_track_recognize):
                        tmp = self.track.recognize()
                        if(tmp==None):
                            self.AI_Uart_CMD(0x01,0x0c,0x02,cmd_data=[0xff])
                        elif(tmp[0]==None):
                            self.AI_Uart_CMD(0x01,0x0c,0x02,cmd_data=[0xff])
                        else:
                            x,y,cx,cy,w,h,pixels,count,code = tmp
                            _cmd_data = [code]
                            _str=str(x)+'|'+str(y)+'|'+str(cx)+'|'+str(cy)+'|'+str(w)+'|'+str(h)+'|'+str(pixels)+'|'+str(count)
                            self.AI_Uart_CMD_String(cmd=0x0c,cmd_type=0x02,cmd_data=_cmd_data,str_buf=_str)
                        # self.k210.flag_track_recognize = 0
                elif(self.k210.mode==COLOR_EXTRACTO_MODE and self.color_ex!=None):
                    if(self.k210.flag_color_ex_recognize):
                        tmp = self.color_ex.recognize()
                        if(tmp==None):
                            self.AI_Uart_CMD(0x01,0x0e,0x02,cmd_data=[0xff])
                        elif(tmp[0]==None):
                            self.AI_Uart_CMD(0x01,0x0e,0x02,cmd_data=[0xff])
                        else:
                            color_l,color_a,color_b= tmp
                            _str=color_l+'|'+color_a+'|'+color_b
                            self.AI_Uart_CMD_String(cmd=0x0e,cmd_type=0x02,str_buf=_str)
                        # self.k210.flag_color_ex_recognize=0
                elif(self.k210.mode==APRILTAG_MODE and self.apriltag!=None):
                    if(self.k210.flag_apriltag_recognize):
                        tmp = self.apriltag.recognize()
                        if(tmp==None):
                            self.AI_Uart_CMD(0x01,0x0f,0x02,cmd_data=[0xff])
                        elif(tmp[0]==None):
                            self.AI_Uart_CMD(0x01,0x0f,0x02,cmd_data=[0xff])   
                        else:
                            tag_family,tag_id = tmp
                            _str=tag_family+'|'+tag_id
                            self.AI_Uart_CMD_String(cmd=0x0f,cmd_type=0x02,str_buf=_str)
                        # self.k210.flag_apriltag_recognize=0
                elif(self.k210.mode==FACTORY_MODE):
                    time.sleep_ms(15)
                    self.button_update_status()
                    self.tf_sn = self.sn_read()
                    if(self.k210.lcd_test):
                        self.lcd_test()
                    elif(self.k210.sensor_test):
                        self.sensor_test()
                    # self.AI_Uart_CMD(0x01,FACTORY_MODE,0x01,cmd_data=[self.btn_A_status,self.btn_B_status,self.tf_status])
                    self.AI_Uart_CMD_String(cmd=FACTORY_MODE,cmd_type=0x01,cmd_data=[self.btn_A_status,self.btn_B_status,self.tf_status],str_buf=str([self.tf_sn]))
            except Exception as e:
                s=str(e)
                if self._send_runtime_uart_error(getattr(self.k210, "mode", DEFAULT_MODE), e):
                    print(s)
                    print("==222==")
                    try:
                        lcd.draw_string(0,180, s, lcd.WHITE, lcd.BLUE)
                        if(len(s)>30):
                            lcd.draw_string(0,220, s[31:-1], lcd.WHITE, lcd.BLUE)
                    except Exception as display_error:
                        print("[error display]", display_error)

    def reset(self):
        self.AI_Uart_CMD(0x01,0x01,0xFF)
        time.sleep_ms(10)
        machine.reset()
    
    _MODE_OBJECTS = {
        CNN_MNIST_MODE: "cnn_mnist",
        OBJECT_RECOGNIZATION_MODE: "yolo_detect",
        KPU_MODEL_MODE: "kpu_model",
        FACE_DETECTION_MODE: "face_detect",
        FACE_RECOGNIZATION_MODE: "fac",
        SELF_LEARNING_CLASSIFIER_MODE: "slc",
        COLOE_MODE: "color",
        QRCODE_MODE: "qrcode",
        TRACK_MODE: "track",
        COLOR_STATISTICS_MODE: "color_statistics",
        COLOR_EXTRACTO_MODE: "color_ex",
        APRILTAG_MODE: "apriltag",
    }

    def _release_mode_objects(self):
        # Include stale references left by an incomplete mode transition.
        if getattr(self, "_mode_release_failed", False):
            raise RuntimeError("mode resource release failed; reset required")
        failed = False
        for name in self._MODE_OBJECTS.values():
            obj = getattr(self, name, None)
            if obj is None:
                continue
            setattr(self, name, None)
            try:
                release = getattr(obj, "__del__", None)
                if release is not None:
                    release()
            except Exception as e:
                print("[switcherMode] release", name, e)
                if name in ("cnn_mnist", "yolo_detect", "face_detect", "fac", "slc", "kpu_model"):
                    failed = True
        if failed:
            self._mode_release_failed = True
            raise RuntimeError("mode resource release failed")

    def switcherMode(self, mode):
        current_mode = self.k210.mode
        if self.k210.sw_lock:
            return False
        self.k210.sw_lock = True
        try:
            self._release_mode_objects()
            if current_mode != DEFAULT_MODE:
                time.sleep(0.1)
            gc.collect()
            self.k210 = self.K210()
            self.k210.sw_lock = True

            if current_mode == DEFAULT_MODE:
                # The previous switch may have completed before its reply arrived.
                self.AI_Uart_CMD(0x01, 0x01, 0xFE)
            else:
                for _ in range(3):
                    self.AI_Uart_CMD(0x01, 0x01, 0xFE)
                    time.sleep_ms(100)
        finally:
            self.k210.sw_lock = False

        if current_mode != DEFAULT_MODE:
            try:
                self.lcd.draw_string(0, 225, 'switcher mode', lcd.WHITE, lcd.BLUE)
            except Exception as e:
                print("[switcherMode] display", e)
        return True

    def change_camera(self,_framesize=sensor.QVGA,_pixformat=sensor.RGB565,_w=320,_h=240,_vflip=0,_hmirror=0,_brightness=0,_contrast=0,_saturation=0,_gain=0,_whitebal=0,_freq=24000000,_dual_buff=False):
        try:
            # self.sensor.reset(choice=_choice,freq=_freq,dual_buff=_dual_buff)
            self.sensor.reset(freq=_freq,dual_buff=_dual_buff)
            self.sensor.set_framesize(_framesize)
            self.sensor.set_pixformat(_pixformat)
        except Exception as e:
            print("[camera init]", e)
            raise
        
        self.sensor.set_vflip(_vflip) 
        self.sensor.set_hmirror(_hmirror) #水平镜像
        self.sensor.set_contrast(_contrast) #对比度
        self.sensor.set_saturation(_saturation) #饱和度
        self.sensor.set_brightness(_brightness) #亮度
        self.sensor.set_auto_whitebal(_whitebal)
        self.sensor.set_auto_gain(_gain)
        self.sensor.set_windowing((_w,_h))
        self.sensor.skip_frames(10)
        self.sensor.run(1)
        time.sleep(0.1)

    def sd_test(self):
        import os
        flag = False
        flag_sd = False

        for v in os.listdir('/'):
            if v == 'sd':
                flag_sd = True
                with open("/sd/_sd.txt", "w") as f:
                    f.close()

        if flag_sd:
            for v in os.listdir('/sd'):
                if v == '_sd.txt':
                    flag = True

        return flag
    
    def lcd_test(self):
        self.k210.sensor_test = False
        COLOR = [lcd.WHITE,lcd.BLACK,lcd.RED,lcd.GREEN,lcd.BLUE]
        for i in range(5):
            self.lcd.clear(COLOR[i])
            time.sleep(1)
        self.k210.lcd_test = False
        time.sleep(1)
        try:
            background = image.Image('/flash/gansu.jpg', copy_to_fb=True)
            self.lcd.display(background)
            del background
        except Exception as e:
            self.lcd.clear(lcd.BLUE)
            self.lcd.draw_string(lcd.width()//2-100,lcd.height()//2-4, "labplus AI Camera XCard", lcd.WHITE, lcd.BLUE) 

    def sensor_test(self):
        self.lcd.display(self.sensor.snapshot())

    def rgb_test(self,r,g,b):
        raise RuntimeError('RGB LED unavailable on this hardware')
    
    def led_test(self):
        for i in range(2):
            self.led.on()
            time.sleep(1.5)
            self.led.off()

    def button_update_status(self):
        self.btn_A_status = self.btn_A.is_pressed()
        self.btn_B_status = self.btn_B.is_pressed() 
    
    def sn_write(self,sn):
        for v in os.listdir('/'):
            if v == 'flash':
                with open("/flash/_sn.txt", "w") as f:
                    f.close()
            
                with open("/flash/_sn.txt", "a") as f:
                    f.write(str(sn))
                    f.write("\n")
                    f.close()
        
    def sn_read(self):
        flag = False
        sn =  ''
        for v in os.listdir('/'):
            if v == 'flash': 
                for v in os.listdir('/flash'):
                    if v == '_sn.txt':
                        flag = True
                        break
            
            if(flag):
                with open("/flash/_sn.txt", "r") as f:
                    sn = f.readline().rstrip()
                    f.close()
                
                return sn
            else:
                return ''
    
       
    
try:
    aiCamera=AICamera()
except Exception as e:
    lcd.clear((0, 0, 255))
    s=str(e)
    print(s)
    lcd.draw_string(0,200, s, lcd.WHITE, lcd.BLUE)
    if(len(s)>20):
        lcd.draw_string(0,220, s[21:-1], lcd.WHITE, lcd.BLUE)
