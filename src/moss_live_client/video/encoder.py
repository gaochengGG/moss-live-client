from fractions import Fraction


class VideoEncoder:
    def __init__(self, stream):
        self.stream = stream
        self._codec = None
        self._index = 0

    def _open(self, width, height):
        import av

        stream = self.stream
        scale = min(1, stream["max_long_side"] / max(width, height))
        codec = av.CodecContext.create("libvpx", "w")
        # 按协商的长边上限等比缩小，宽高取偶数以适配 YUV 4:2:0 色度采样。
        codec.width = max(2, int(width * scale) // 2 * 2)
        codec.height = max(2, int(height * scale) // 2 * 2)
        codec.pix_fmt = "yuv420p"
        codec.time_base = Fraction(1, stream["fps"])
        codec.framerate = Fraction(stream["fps"])
        codec.bit_rate = stream["bitrate_kbps"] * 1000
        codec.gop_size = max(1, stream["fps"] * stream["keyframe_interval_ms"] // 1000)
        codec.options = {"deadline": "realtime", "cpu-used": "8", "lag-in-frames": "0"}
        codec.open()
        return codec

    def encode(self, image):
        import av

        if self._codec is None:
            self._codec = self._open(image.shape[1], image.shape[0])
        codec = self._codec
        frame = av.VideoFrame.from_ndarray(image, format="bgr24")
        frame = frame.reformat(width=codec.width, height=codec.height, format=codec.pix_fmt)
        frame.pts = self._index
        self._index += 1
        (packet,) = codec.encode(frame)
        return bytes(packet), packet.is_keyframe

    def close(self):
        self._codec = None
        self._index = 0
