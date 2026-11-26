"""
Embedded Dual-Camera & Audio Streaming Engine for Rockchip RK3576 AIoT Platforms.
"""

from .video import FrameStore, build_ffmpeg_video_cmd, capture_pipe_jpeg
from .audio import build_ffmpeg_audio_cmd, set_wpctl_default_source
from .server import StreamHandler, ReusableThreadingHTTPServer, board_ip

__all__ = [
    "FrameStore",
    "build_ffmpeg_video_cmd",
    "capture_pipe_jpeg",
    "build_ffmpeg_audio_cmd",
    "set_wpctl_default_source",
    "StreamHandler",
    "ReusableThreadingHTTPServer",
    "board_ip",
]
