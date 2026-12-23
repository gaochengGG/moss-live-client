import struct

from ..audio.chunk import AudioChunk


def audio_chunk(context, pcm: bytes) -> AudioChunk:
    if not context or not pcm or len(pcm) % 2:
        raise ConnectionError("音频片段缺少关联信息或 PCM 长度异常")
    return AudioChunk(pcm, context["run_id"], context["chunk_id"])


def video_frame(payload: bytes, samples: int, keyframe: bool) -> bytes:
    # 10 字节小端包头依次为摄像头标记、16 kHz 麦克风采样计数、关键帧标志。
    return struct.pack("<BQB", 5, samples, keyframe) + payload
