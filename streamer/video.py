"""
Video capture pipeline and frame synchronization buffer using FFmpeg and V4L2.
"""

import os
import signal
import subprocess
import threading
import time
from typing import Dict, List, Optional, Tuple


def build_ffmpeg_video_cmd(
    name: str,
    device: str,
    width: int,
    height: int,
    fps: int,
    rotate_angle: int = 180,
) -> List[str]:
    """
    Constructs high-performance FFmpeg command line for V4L2 video capture.
    - For MIPI CSI: Captures raw NV12, applies hardware/software flip/rotation, outputs MJPEG stream.
    - For USB UVC: Directly copies camera-encoded MJPEG frames to maximize throughput and minimize CPU load.
    """
    vf_parts = [f"fps={fps}"]
    if name == "mipi":
        if rotate_angle == 180:
            vf_parts.append("hflip,vflip")
        elif rotate_angle == 90:
            vf_parts.append("transpose=1")
        elif rotate_angle == 270:
            vf_parts.append("transpose=2")

        return [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-f",
            "v4l2",
            "-pix_fmt",
            "nv12",
            "-video_size",
            f"{width}x{height}",
            "-thread_queue_size",
            "1024",
            "-i",
            device,
            "-vf",
            ",".join(vf_parts),
            "-c:v",
            "mjpeg",
            "-q:v",
            "5",
            "-f",
            "image2pipe",
            "pipe:1",
        ]

    # USB camera: pass-through stream copy
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-fflags",
        "+genpts",
        "-f",
        "v4l2",
        "-input_format",
        "mjpeg",
        "-framerate",
        str(fps),
        "-video_size",
        f"{width}x{height}",
        "-thread_queue_size",
        "1024",
        "-i",
        device,
        "-c:v",
        "copy",
        "-f",
        "image2pipe",
        "pipe:1",
    ]


class FrameStore:
    """
    Thread-safe double-buffered frame storage with condition variable synchronization.
    Allows multiple web clients to wait for the newest JPEG frame without polling.
    """

    def __init__(self):
        self.cond = threading.Condition()
        self.jpeg: Optional[bytes] = None
        self.seq: int = 0
        self.width: int = 0
        self.height: int = 0
        self.fps: float = 0.0

    def publish(self, jpeg: bytes, width: int, height: int, fps: float):
        with self.cond:
            self.jpeg = jpeg
            self.width = width
            self.height = height
            self.fps = fps
            self.seq += 1
            self.cond.notify_all()

    def wait_next(self, last_seq: int, timeout: float = 2.0, stop_event: Optional[threading.Event] = None) -> Tuple[Optional[bytes], int]:
        with self.cond:
            self.cond.wait_for(
                lambda: self.seq != last_seq or (stop_event is not None and stop_event.is_set()),
                timeout,
            )
            return self.jpeg, self.seq


def terminate_proc(proc: Optional[subprocess.Popen]):
    """Safely terminates subprocess process group with SIGTERM followed by SIGKILL."""
    if proc is None or proc.poll() is not None:
        return
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, AttributeError):
        try:
            proc.terminate()
        except Exception:
            pass

    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            proc.wait(timeout=1)
        except Exception:
            pass


def capture_pipe_jpeg(
    name: str,
    cmd: List[str],
    store: FrameStore,
    width: int,
    height: int,
    stop_event: threading.Event,
):
    """
    Spawns FFmpeg and parses JPEG frames boundary by boundary (SOI 0xFFD8 to EOI 0xFFD9).
    Publishes valid frames into the FrameStore.
    """
    SOI = b"\xff\xd8"
    EOI = b"\xff\xd9"
    log_path = f"/tmp/cam_{name}.log"
    proc = None

    try:
        log_file = open(log_path, "w")
    except OSError:
        log_file = subprocess.DEVNULL

    try:
        print(f"[capture:{name}] Starting FFmpeg: {' '.join(cmd)}", flush=True)
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=log_file,
            bufsize=8 * 1024 * 1024,
            start_new_session=True,
        )

        buf = bytearray()
        frames = 0
        t0 = time.time()
        fps = 0.0

        while not stop_event.is_set():
            chunk = proc.stdout.read(131072) if proc.stdout else b""
            if not chunk:
                if proc.poll() is not None:
                    print(f"[capture:{name}] FFmpeg exited with code {proc.returncode}. Log: {log_path}", flush=True)
                    break
                time.sleep(0.005)
                continue

            buf.extend(chunk)

            while True:
                start = buf.find(SOI)
                if start == -1:
                    if len(buf) > 1:
                        del buf[:-1]
                    break
                if start > 0:
                    del buf[:start]

                end = buf.find(EOI, 2)
                if end == -1:
                    break

                jpeg = bytes(buf[: end + 2])
                del buf[: end + 2]

                frames += 1
                now = time.time()
                if now - t0 >= 1.0:
                    fps = frames / (now - t0)
                    frames = 0
                    t0 = now

                store.publish(jpeg, width, height, fps)
    finally:
        terminate_proc(proc)
        if log_file != subprocess.DEVNULL:
            try:
                log_file.close()
            except Exception:
                pass
