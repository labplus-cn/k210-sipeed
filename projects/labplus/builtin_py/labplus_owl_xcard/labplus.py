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
KPU_MODEL_MODE = 11 # 水果分拣内置模型，KPU 分类识别
CNN_MNIST_MODE = 17
FACTORY_MODE = 99
# XCard keeps the six requested camera functions and excludes unused legacy modes.
# Mode 11 uses the built-in model at 0xC50000.
UNSUPPORTED_MODE_IDS = (2, 8, 10, 12, 13, 14, 15, 16, 20)
BUILTIN_TARGET_MODEL_ADDR = BUILTIN_MODEL_ADDR
SLC_WORKSPACE_MARKER = 0xC7
SLC_WORKSPACE_OFFLINE = 1
SLC_WORKSPACE_CREATIVE = 2
FACE_CONFIRM_FRAMES = 3
FACE_DATA_USER = 0
FACE_DATA_BUILTIN = 1

def show_text_screen(screen, text, x=4, y=176, frame=None):
    """在图像上使用统一的白字黑描边显示状态信息。"""
    if frame is None:
        frame = image.Image(size=(320, 240))
    Draw_CJK_String(text, x, y, frame, color=PROMPT_TEXT_COLOR, scale=1,
                    outline_width=PROMPT_OUTLINE_WIDTH)
    screen.display(frame)


def show_boot_logo(screen, message=None):
    try:
        frame = image.Image('/flash/gansu.jpg', copy_to_fb=True)
        try:
            if message:
                Draw_CJK_String(message, 4, 176, frame, color=PROMPT_TEXT_COLOR, scale=1,
                                outline_width=PROMPT_OUTLINE_WIDTH)
            screen.display(frame)
        finally:
            del frame
        return True
    except Exception as error:
        print('[boot logo]', error)
        return False
    finally:
        gc.collect()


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
            self.face_candidate = None
            self.face_candidate_count = 0
            self.face_candidate_source = None
            self.flag_yolo_recognize = 0
            self.flag_face_detection = 0
            self.flag_slc_recognize = 0
            self.flag_slc_add = 0
            self.slc_mode_name = ''
            self.slc_lode_mode_name = ''
            self.flag_slc_mode_save = 0
            self.flag_slc_mode_load = 0
            self.slc_transaction = None
            self.slc_transaction_status = 0
            #
            self.flag_color_add = 0
            self.flag_color_recognize = 0
            self.flag_kpu_recognize = 0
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
        if not show_boot_logo(self.lcd):
            show_text_screen(self.lcd, 'labplus AI Camera XCard', 4, 100)

        self.change_camera()
        # Sensor initialization can disturb the LCD contents.
        if not show_boot_logo(self.lcd):
            show_text_screen(self.lcd, 'labplus AI Camera XCard', 4, 100)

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
        if cmd[2] == 0x01 and cmd[3] == 0x01 and cmd[4] == 0xF7:
            token = [cmd[5], cmd[6], cmd[7]]
            try:
                mac = self._mac_read_for_query()
                status = 1
            except Exception as error:
                status, mac = 0, str(error) or 'MAC read failed'
            self.AI_Uart_CMD_String(0x01, 0xF7, token + [status], str_buf=mac)
            return
        if cmd[2] == 0x01 and cmd[3] == 0x01 and cmd[4] == 0xF8:
            # An independent read: preserve the active model and echo the token.
            token = [cmd[5], cmd[6], cmd[7]]
            try:
                sn = self._sn_read_for_query()
                if len(sn.encode('utf-8')) > 255:
                    status, sn = 0, 'SN exceeds 255 bytes'
                else:
                    status = 1
            except Exception:
                status, sn = 0, 'SN read failed'
            self.AI_Uart_CMD_String(0x01, 0xF8, token + [status], str_buf=sn)
            return
        if cmd[2] == 0x01 and cmd[3] == 0x01 and cmd[4] == 0xF9 and cmd[5] in (1, 2):
            # Capability 1: canvas unavailable; 2: XCard workspaces. The
            # fourth result byte advertises the optional face-source protocol.
            capability = cmd[5]
            self.AI_Uart_CMD(0x01, 0x01, 0xF9,
                             [capability, int(capability == 2), cmd[6], int(capability == 2),
                              int(capability == 2)])
            return
        if cmd[2] == 0x01 and cmd[3] == SELF_LEARNING_CLASSIFIER_MODE and cmd[4] == 0x06:
            transaction = tuple(cmd[5:9])  # workspace, three-byte transaction identifier
            classifier = getattr(self, 'slc', None)
            expected = ('/flash/xcard_slc_offline.classifier' if transaction[0] == 1 else
                        '/flash/xcard_slc_creative.classifier' if transaction[0] == 2 else None)
            current = getattr(self.k210, 'slc_transaction', None)
            if (self.k210.mode != SELF_LEARNING_CLASSIFIER_MODE or classifier is None or expected is None
                    or getattr(classifier, 'storage_path', None) != expected):
                status = 4
            elif current == transaction:
                status = self.k210.slc_transaction_status
            elif getattr(self.k210, 'slc_transaction_status', 0) == 1:
                status = 4
            else:
                status = 0
            self.AI_Uart_CMD(0x01, SELF_LEARNING_CLASSIFIER_MODE, 0x06,
                             [status] + list(transaction))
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
                    FACE_RECOGNIZATION_MODE, SELF_LEARNING_CLASSIFIER_MODE, COLOE_MODE):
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
        stage = getattr(self, '_last_slc_error_stage', None)
        self._last_slc_error_stage = None
        if mode == SELF_LEARNING_CLASSIFIER_MODE and stage:
            text = 'SLC ' + stage + ': ' + text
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
        if feature not in ('face', 'color'):
            raise ValueError('invalid workspace feature')
        return '/flash/xcard_' + feature + '_' + workspace + '.txt'

    @staticmethod
    def _reject_workspace_legacy_path(name):
        # The native classifier uses C strings, which terminate at NUL.
        if '\x00' in name:
            raise ValueError('invalid classifier path')
        basename = name.replace('\\', '/').split('/')[-1]
        if basename == 'xcard_face_builtin.txt':
            raise ValueError('reserved built-in face database path')
        for workspace in ('offline', 'creative'):
            for feature in ('face', 'color'):
                base = 'xcard_' + feature + '_' + workspace + '.txt'
                if basename in (base, base + '.bak', base + '.new'):
                    raise ValueError('reserved workspace path')
            slc_base = 'xcard_slc_' + workspace + '.classifier'
            if basename == slc_base or basename.startswith(slc_base + '.'):
                raise ValueError('reserved workspace path')

    def _stable_face_result(self, status, face_id, similarity, source=None):
        key = (status,
               face_id if status == FACE_RESULT_REGISTERED else None,
               source if status == FACE_RESULT_REGISTERED else None)
        if self.k210.face_candidate == key:
            self.k210.face_candidate_count += 1
        else:
            self.k210.face_candidate = key
            self.k210.face_candidate_count = 1
        self.k210.face_candidate_source = source if status == FACE_RESULT_REGISTERED else None
        if self.k210.face_candidate_count < FACE_CONFIRM_FRAMES:
            return None
        self.k210.face_candidate_count = FACE_CONFIRM_FRAMES
        return status, face_id, similarity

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
                    self.btn_A.rebind()
                    self.btn_B.rebind()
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
                    face_source = CMD[12] if CMD[10] == SLC_WORKSPACE_MARKER else FACE_DATA_USER
                    if face_source not in (FACE_DATA_USER, FACE_DATA_BUILTIN):
                        raise ValueError('invalid face data source')
                    if record_path is not None and not 1 <= _face_num <= 2:
                        raise ValueError('workspace supports one or two faces')
                    self.fac=Face_recognization(sensor=self.sensor, kpu=self.kpu,
                                                lcd=self.lcd, face_num=_face_num,
                                                accuracy=_accuracy, record_path=record_path,
                                                face_source=face_source)
                elif(CMD[3]==0x05 and CMD[4]==0x02):
                    if getattr(self.fac, 'face_source', FACE_DATA_USER) == FACE_DATA_BUILTIN:
                        raise RuntimeError('built-in face database is read-only')
                    self.k210.flag_add = 0
                    self.k210.flag_fac_recognize = 0
                    self.k210.face_candidate = None
                    self.k210.face_candidate_count = 0
                    self.k210.face_candidate_source = None
                    self.fac.flag_add = 0
                    self.fac.clear_data()
                    self.fac.tmp_num = 0
                    self.fac._face_press_sequence = getattr(self.fac, '_face_press_sequence', 0)
                    self.fac._face_press_handled = self.fac._face_press_sequence
                    self.fac._face_press_last_ms = None
                    self.fac.flag_add = 1
                    self.k210.flag_add = 1
                elif(CMD[3]==0x05 and CMD[4]==0x03):
                    if(self.fac.flag_add!=1):
                        self.k210.flag_add = 0
                        if not self.k210.flag_fac_recognize:
                            self.k210.face_candidate = None
                            self.k210.face_candidate_count = 0
                            self.k210.face_candidate_source = None
                        self.k210.flag_fac_recognize = 1
                elif(CMD[3]==SELF_LEARNING_CLASSIFIER_MODE and CMD[4]==0x01):
                    self.k210.mode = SELF_LEARNING_CLASSIFIER_MODE
                    _choice=CMD[7];_class_num=CMD[5];_sample_num=CMD[6]
                    # The byte remains in the protocol for compatibility. The threshold is fixed.
                    if CMD[9] == 0xA5 and CMD[8] != 60:
                        raise ValueError('self learning threshold is fixed at 6')
                    storage_path = self._workspace_path(CMD, 'slc')
                    if storage_path is not None:
                        if not 2 <= _class_num <= 255:
                            raise ValueError('workspace classifier requires 2..255 classes')
                        if _sample_num not in (20, 30, 40):
                            raise ValueError('workspace requires 20, 30 or 40 training images')
                    self.slc=Self_learning_classifier(sensor=self.sensor, kpu=self.kpu, lcd=self.lcd, class_num=_class_num, sample_num=_sample_num, threshold=6, storage_path=storage_path)
                elif(CMD[3]==SELF_LEARNING_CLASSIFIER_MODE and CMD[4]==0x02):
                    if(self.slc!=None):
                        transaction = tuple(CMD[6:10]) if CMD[5] == 0xD6 else None
                        if transaction is not None:
                            workspace = transaction[0]
                            expected_path = ('/flash/xcard_slc_offline.classifier' if workspace == 1
                                             else '/flash/xcard_slc_creative.classifier' if workspace == 2
                                             else None)
                            if (self.k210.mode != SELF_LEARNING_CLASSIFIER_MODE or expected_path is None
                                    or self.slc.storage_path != expected_path):
                                raise ValueError('classifier workspace mismatch')
                            if getattr(self.k210, 'slc_transaction', None) == transaction:
                                return
                            if getattr(self.k210, 'slc_transaction_status', 0) == 1:
                                raise RuntimeError('classifier training already in progress')
                            self.k210.slc_transaction = transaction
                            self.k210.slc_transaction_status = 1
                        if self.k210.flag_slc_mode_load:
                            if transaction is not None:
                                self.k210.slc_transaction_status = 3
                            raise RuntimeError('classifier operation pending')
                        try:
                            self.slc.start_new_training()
                        except Exception:
                            if transaction is not None:
                                self.k210.slc_transaction_status = 3
                            raise
                        self.k210.flag_slc_recognize = 0
                elif(CMD[3]==SELF_LEARNING_CLASSIFIER_MODE and CMD[4]==0x03):
                    if(self.slc!=None):
                        if(self.slc.flag_add_class==0 and self.slc.flag_add_sample==0 and self.slc.flag_train==0 and self.k210.flag_slc_mode_load==0):
                            self.k210.flag_slc_recognize = 1
                elif(CMD[3]==COLOE_MODE and CMD[4]==0x01):
                    self.k210.mode = COLOE_MODE
                    record_path = self._workspace_path(CMD, 'color')
                    read_only = record_path == '/flash/xcard_color_offline.txt'
                    self.color = Color(sensor=self.sensor,lcd=self.lcd,
                                       record_path=record_path, read_only=read_only)
                elif(CMD[3]==COLOE_MODE and CMD[4]==0x02):
                    if getattr(self.color, 'read_only', False):
                        raise RuntimeError('offline built-in color data cannot be annotated')
                    if (self.color.record_path.startswith('/flash/xcard_color_')
                            and not 1 <= CMD[5] <= 3):
                        raise ValueError('workspace supports one to three colors')
                    self.color.flag_add = 0
                    self.k210.flag_color_recognize = 0
                    self.color.clear_data()
                    self.color._enrollment_target = CMD[5]
                    self.k210.flag_color_add = CMD[5]
                    self.color.flag_add = 1
                elif(CMD[3]==COLOE_MODE and CMD[4]==0x03):
                    if(self.color.flag_add==0):
                        self.k210.flag_color_recognize = 1
                elif(CMD[3]==KPU_MODEL_MODE and CMD[4]==0x03 and self.kpu_model!=None):
                    self.k210.flag_kpu_recognize = 1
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
                    _str = str(str_temp.decode('UTF-8'))
                    values = eval(_str)
                    if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str):
                        raise ValueError('invalid factory SN payload')
                    sn = values[0]
                    if '\r' in sn or '\n' in sn:
                        raise ValueError('SN cannot contain a line break')
                    self.sn_write(sn)
                    self.tf_sn = str(sn)
                    
    def _train_classifier(self):
        self._last_slc_error_stage = None
        save_path = None
        if self.slc.storage_path is None and self.k210.flag_slc_mode_save:
            save_path = self.k210.slc_mode_name
        self.k210.flag_slc_mode_save = 0
        try:
            self.slc.train()
            if save_path is not None:
                self.slc.save_classifier(save_path)
            elif self.slc.storage_path is not None:
                if self.k210.slc_transaction is not None:
                    self.k210.slc_transaction_status = 2
                self.AI_Uart_CMD(0x01, 0x06, 0x04, [1])
        except Exception:
            self._last_slc_error_stage = getattr(self.slc, '_operation_stage', None)
            if self.k210.slc_transaction is not None:
                self.k210.slc_transaction_status = 3
            raise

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
                        try:
                            stable = self.fac.face_recognize(self._stable_face_result)
                        except Exception:
                            self.k210.face_candidate = None
                            self.k210.face_candidate_count = 0
                            self.k210.face_candidate_source = None
                            raise
                        if stable is None:
                            continue
                        result_status, face_id, similarity = stable
                        source = self.k210.face_candidate_source
                        if result_status == FACE_RESULT_NO_FACE:
                            result_data = [FACE_RESULT_NO_FACE, 0xff, 0, 0xff]
                        elif result_status == FACE_RESULT_UNREGISTERED:
                            result_data = [FACE_RESULT_UNREGISTERED, int(similarity), 0, 0xff]
                        elif result_status == FACE_RESULT_REGISTERED:
                            result_data = [FACE_RESULT_REGISTERED, int(face_id),
                                           int(similarity), int(source)]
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
                        self._train_classifier()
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
                        show_text_screen(self.lcd, s[:76])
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
                if name in ("cnn_mnist", "yolo_detect", "face_detect", "fac", "slc", "color", "kpu_model"):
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
                show_text_screen(self.lcd, '切换模式中', 4, 200)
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
        if not show_boot_logo(self.lcd):
            show_text_screen(self.lcd, 'labplus AI Camera XCard', 4, 100)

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
        with open("/flash/_sn.txt", "w") as f:
            f.write(str(sn))
            f.write("\n")
        return str(sn)
        
    def sn_read(self):
        try:
            with open("/flash/_sn.txt", "r") as f:
                return f.readline().rstrip("\r\n")
        except OSError:
            return ''

    def _sn_read_for_query(self):
        try:
            with open('/flash/_sn.txt', 'r') as f:
                return f.readline().rstrip('\r\n')
        except OSError as error:
            if error.args and error.args[0] == 2:  # ENOENT: no SN stored yet.
                return ''
            raise

    def _mac_read_for_query(self):
        """Derive a stable locally administered unicast address from the chip UID."""
        import machine
        import uhashlib
        uid = machine.unique_id()
        if (not isinstance(uid, (bytes, bytearray)) or len(uid) != 32
                or all(value == 0 for value in uid)
                or all(value == 255 for value in uid)):
            raise ValueError('invalid chip UID')
        digest = uhashlib.sha256(b'xcard-k210-mac-v1\x00' + bytes(uid)).digest()
        address = bytearray(digest[:6])
        address[0] = (address[0] & 0xFC) | 0x02
        return ':'.join('%02X' % value for value in address)
    
       
    
try:
    aiCamera=AICamera()
except Exception as e:
    s = str(e)
    print(s)
    try:
        # Keep the logo visible on initialization errors; the USB/serial
        # console may not be connected when this camera is powered alone.
        lcd.init(freq=15000000, invert=1)
        lcd.rotation(2)
        if not show_boot_logo(lcd, s[:76]):
            show_text_screen(lcd, s[:76])
    except Exception as display_error:
        print('[boot error display]', display_error)
