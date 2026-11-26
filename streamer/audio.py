"""
Audio capture pipeline interfacing with ALSA, PipeWire, and the on-board ES8311 codec.
"""

import subprocess
import threading
from typing import List, Optional


def build_ffmpeg_audio_cmd(
    alsa_device: str,
    rate: int = 16000,
    channels: int = 2,
    gain: float = 1.0,
) -> List[str]:
    """
    Constructs FFmpeg command to capture ALSA/PipeWire audio and encode to AAC ADTS stream.
    """
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-f",
        "alsa",
        "-use_wallclock_as_timestamps",
        "1",
        "-thread_queue_size",
        "2048",
        "-ar",
        str(rate),
        "-ac",
        str(channels),
        "-i",
        alsa_device,
        "-af",
        f"volume={gain},asetpts=PTS-STARTPTS",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-f",
        "adts",
        "pipe:1",
    ]


def set_wpctl_default_source(node_id: Optional[str]):
    """Sets PipeWire default audio source dynamically via wpctl."""
    if not node_id:
        return
    try:
        subprocess.run(
            ["wpctl", "set-default", str(node_id)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        pass


def log_audio_errors(name: str, stderr_pipe, stop_event: threading.Event):
    """Monitors FFmpeg audio stderr stream for underruns or buffer errors."""
    try:
        if stderr_pipe is None:
            return
        for line in stderr_pipe:
            if stop_event.is_set():
                break
            msg = line.decode("utf-8", errors="replace").rstrip()
            if msg:
                print(f"[audio:{name}] {msg}", flush=True)
    except Exception:
        pass
