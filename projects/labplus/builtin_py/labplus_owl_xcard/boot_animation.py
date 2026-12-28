"""Optional XCard boot-frame demonstration; missing assets use the normal splash."""
import gc
import image
import os
import time

FRAME_COUNT = 12
FRAME_PERIOD_MS = 150
FRAME_PATH = '/flash/xboot%d.jpg'


def play(lcd, uart):
    """Play all installed frames; leave UART input for the normal listener."""
    try:
        os.stat(FRAME_PATH % 0)
    except OSError:
        return False

    start = time.ticks_ms()
    shown = 0
    try:
        for index in range(FRAME_COUNT):
            frame_start = time.ticks_ms()
            frame = image.Image(FRAME_PATH % index, copy_to_fb=True)
            try:
                lcd.display(frame)
            finally:
                del frame
            shown += 1
            while time.ticks_diff(time.ticks_ms(), frame_start) < FRAME_PERIOD_MS:
                time.sleep_ms(10)
    except Exception as error:
        print('[boot animation] frame error:', error)
        return False
    finally:
        gc.collect()
        print('[boot animation] frames={}, elapsed={} ms'.format(
            shown, time.ticks_diff(time.ticks_ms(), start)))
    return shown == FRAME_COUNT
