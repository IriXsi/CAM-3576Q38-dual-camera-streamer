"""
Video capture pipeline, robust JPEG stream parser, and frame synchronization buffer.
Supports software MJPEG encoding and optional Rockchip MPP hardware encoding.
"""

import os
import signal
import subprocess
import threading
import time
from typing import List, Optional, Tuple


def build_ffmpeg_video_cmd(
    name: str,
    device: str,
    width: int,
    height: int,
    fps: int,
    rotate_angle: int = 180,
) -> List[str]:
    """
    Constructs FFmpeg command line for V4L2 video capture.
    - For MIPI CSI: Captures raw NV12 from V4L2 device, applies orientation filter,
      and encodes to MJPEG using FFmpeg software encoder (-c:v mjpeg).
    - For USB UVC: Pass-through stream copy (no re-encode) since UVC camera outputs MJPEG directly.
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
            "-nostdin",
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

    # USB camera: pass-through stream copy (no re-encoding)
    return [
        "ffmpeg",
        "-nostdin",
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
    Thread-safe single-frame storage with condition variable synchronization.
    Maintains the latest published JPEG frame and notifies waiting web client threads.
    """

    def __init__(self):
        self.cond = threading.Condition()
        self.jpeg: Optional[bytes] = None
        self.seq: int = 0
        self.width: int = 0
        self.height: int = 0
        self.fps: float = 0.0
        self.is_online: bool = False

    def publish(self, jpeg: bytes, width: int, height: int, fps: float):
        with self.cond:
            self.jpeg = jpeg
            self.width = width
            self.height = height
            self.fps = fps
            self.is_online = True
            self.seq += 1
            self.cond.notify_all()

    def set_offline(self):
        with self.cond:
            self.is_online = False
            self.fps = 0.0
            self.seq += 1
            self.cond.notify_all()

    def wait_next(
        self,
        last_seq: int,
        timeout: float = 2.0,
        stop_event: Optional[threading.Event] = None,
    ) -> Tuple[Optional[bytes], int, bool]:
        """Returns (jpeg_bytes, current_seq, is_online)."""
        with self.cond:
            self.cond.wait_for(
                lambda: self.seq != last_seq or (stop_event is not None and stop_event.is_set()),
                timeout,
            )
            return self.jpeg, self.seq, self.is_online


def terminate_proc(proc: Optional[subprocess.Popen]):
    """
    Safely terminates a subprocess.
    Signals the process group only if the process was created in its own session,
    ensuring it never signals or terminates the calling runner's process group.
    """
    if proc is None or proc.poll() is not None:
        return

    # Check process group safety
    try:
        current_pgid = os.getpgrp() if hasattr(os, "getpgrp") else -1
        child_pgid = os.getpgid(proc.pid) if hasattr(os, "getpgid") else -1
        if child_pgid > 0 and child_pgid != current_pgid:
            os.killpg(child_pgid, signal.SIGTERM)
        else:
            proc.terminate()
    except (ProcessLookupError, AttributeError, PermissionError, OSError):
        try:
            proc.terminate()
        except Exception:
            pass

    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            current_pgid = os.getpgrp() if hasattr(os, "getpgrp") else -1
            child_pgid = os.getpgid(proc.pid) if hasattr(os, "getpgid") else -1
            if child_pgid > 0 and child_pgid != current_pgid:
                os.killpg(child_pgid, signal.SIGKILL)
            else:
                proc.kill()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            proc.wait(timeout=1)
        except Exception:
            pass


def extract_jpeg_frames(buffer: bytearray) -> List[bytes]:
    """
    Extracts complete JPEG frames from a byte stream buffer using SOI (0xFFD8) and EOI (0xFFD9).
    Consumes extracted bytes from buffer in place.
    Safely discards non-JPEG inter-frame bytes while preserving any trailing 0xFF byte
    that may form the start of an SOI marker in the subsequent chunk.
    """
    SOI = b"\xff\xd8"
    EOI = b"\xff\xd9"
    frames = []

    while True:
        start = buffer.find(SOI)
        if start == -1:
            # If no SOI marker exists, discard all bytes except a possible trailing 0xFF
            if buffer.endswith(b"\xff"):
                del buffer[:-1]
            else:
                buffer.clear()
            break

        if start > 0:
            del buffer[:start]

        end = buffer.find(EOI, 2)
        if end == -1:
            # Frame is incomplete; wait for more chunks
            break

        jpeg = bytes(buffer[: end + 2])
        del buffer[: end + 2]
        frames.append(jpeg)

    return frames


def capture_pipe_jpeg(
    name: str,
    cmd: List[str],
    store: FrameStore,
    width: int,
    height: int,
    stop_event: threading.Event,
    log_dir: str = "./logs",
    max_backoff: float = 10.0,
):
    """
    Spawns FFmpeg, parses JPEG frames, and publishes them to FrameStore.
    Includes an automatic restart loop with exponential backoff on process failure.
    """
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f"cam_{name}.log")
    backoff = 1.0

    while not stop_event.is_set():
        proc = None
        log_file = None
        try:
            log_file = open(log_path, "a")
            log_file.write(f"\n--- Starting capture:{name} at {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
            log_file.flush()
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
            frames_count = 0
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
                extracted = extract_jpeg_frames(buf)
                for jpeg in extracted:
                    frames_count += 1
                    now = time.time()
                    if now - t0 >= 1.0:
                        fps = frames_count / (now - t0)
                        frames_count = 0
                        t0 = now

                    store.publish(jpeg, width, height, fps)
                    backoff = 1.0  # Reset backoff on successful frame delivery

        except Exception as e:
            print(f"[capture:{name}] Exception in capture thread: {e}", flush=True)
        finally:
            terminate_proc(proc)
            if log_file not in (None, subprocess.DEVNULL):
                try:
                    log_file.close()
                except Exception:
                    pass

        if stop_event.is_set():
            break

        store.set_offline()
        print(f"[capture:{name}] Connection lost. Retrying in {backoff:.1f}s...", flush=True)
        # Sleep in short increments to respond quickly to stop_event
        sleep_until = time.time() + backoff
        while time.time() < sleep_until and not stop_event.is_set():
            time.sleep(0.1)
        backoff = min(backoff * 2.0, max_backoff)

