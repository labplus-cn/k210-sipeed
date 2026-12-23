"""Optional XCard boot-frame demonstration; missing assets use the normal splash."""
import gc
import image
import os
import time

FRAME_COUNT = 6
FRAME_PERIOD_MS = 150
FRAME_PATH = '/flash/xboot%d.jpg'


def play(lcd, uart):
    """Display installed JPEG frames until complete or UART traffic arrives.

    Returns True if at least one frame was displayed. Input remains in the
    UART buffer for the normal listener; this function never reads commands.
    """
    try:
        os.stat(FRAME_PATH % 0)
    except OSError:
        return False

    start = time.ticks_ms()
    shown = 0
    interrupted = False
    try:
        for index in range(FRAME_COUNT):
            if uart.any():
                interrupted = True
                break
            frame_start = time.ticks_ms()
            frame = image.Image(FRAME_PATH % index, copy_to_fb=True)
            try:
                lcd.display(frame)
            finally:
                del frame
            shown += 1
            while time.ticks_diff(time.ticks_ms(), frame_start) < FRAME_PERIOD_MS:
                if uart.any():
                    interrupted = True
                    break
                time.sleep_ms(10)
            if interrupted:
                break
    except Exception as error:
        print('[boot animation] frame error:', error)
        return False
    finally:
        gc.collect()
        print('[boot animation] frames={}, elapsed={} ms, uart_pending={}'.format(
            shown, time.ticks_diff(time.ticks_ms(), start), interrupted))
    return shown > 0
