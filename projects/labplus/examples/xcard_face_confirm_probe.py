"""仅供实机诊断，记录 XCard 摄像头内部的人脸三帧确认。"""
import time


def install(camera):
    """在摄像头调用 uart_listen() 前安装，日志输出到标准控制台。"""
    original = camera._stable_face_result

    def trace(status, face_id, similarity, source=None):
        result = original(status, face_id, similarity, source=source)
        print('[FACE3]', time.ticks_ms(), 'status', status, 'id', face_id,
              'source', source, 'score', similarity,
              'count', camera.k210.face_candidate_count,
              'confirmed', 1 if result is not None else 0)
        return result

    camera._stable_face_result = trace
