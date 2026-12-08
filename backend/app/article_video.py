"""Probe MP4 uploads with PyAV and reuse immutable, scoped article media storage."""
from io import BytesIO
import math
import av
from .errors import DomainError
from .media import store_bytes


def store_video(db, settings, identity, data):
    if len(data) > settings.max_video_bytes:
        raise DomainError(413, "video_too_large", "视频不能超过50MiB")
    try:
        if len(data) < 12 or data[4:8] != b"ftyp":
            raise ValueError("MP4 container required")
        with av.open(BytesIO(data), mode="r") as container:
            if "mp4" not in container.format.name.split(",") or len(container.streams.video) != 1:
                raise ValueError("one MP4 video stream required")
            stream = container.streams.video[0]
            width, height = stream.codec_context.width, stream.codec_context.height
            if stream.codec_context.name != "h264" or any(item.codec_context.name != "aac" for item in container.streams.audio):
                raise ValueError("H.264/AAC required")
            if width <= 0 or height <= 0 or width * height > settings.max_video_pixels:
                raise ValueError("video pixel limit")
            duration = container.duration / av.time_base if container.duration is not None else float(stream.duration * stream.time_base) if stream.duration is not None and stream.time_base else 0
            if not math.isfinite(duration) or not 0 < duration <= settings.max_video_seconds:
                raise ValueError("video duration limit")
            stream.codec_context.thread_count = 1
            frame = next(container.decode(stream))
            if frame.width != width or frame.height != height:
                raise ValueError("video dimensions changed")
            # 服务器能解码不代表浏览器能播放；排除常见浏览器不支持的 High 10/4:2:2/4:4:4。
            if frame.format.name not in {"yuv420p", "yuvj420p"}:
                raise ValueError("8-bit 4:2:0 required for browser playback")
    except (av.error.FFmpegError, ValueError, StopIteration, OverflowError):
        raise DomainError(422, "invalid_video", "请上传MP4视频：H.264、8位YUV420（非10位或4:4:4）、可选AAC音频，最长30分钟，分辨率不超过4K") from None
    return store_bytes(db, settings, identity, data, "article", "video/mp4", width, height)
