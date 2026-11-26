"""
Audio capture pipeline interfacing with ALSA, PipeWire, and the on-board ES8311 codec.
Features shared multi-subscriber broadcast buffering to prevent multiple FFmpeg instances.
"""

import os
import queue
import subprocess
import threading
import time
from typing import List, Optional, Set

from .video import terminate_proc


def build_ffmpeg_audio_cmd(
    alsa_device: str,
    rate: int = 16000,
    channels: int = 2,
    gain: float = 1.0,
) -> List[str]:
    """
    Constructs FFmpeg command to capture ALSA/PipeWire audio and encode to an AAC ADTS stream.
    Includes -nostdin to prevent terminal mode interference.
    """
    return [
        "ffmpeg",
        "-nostdin",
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


class AudioBroadcaster:
    """
    Broadcasts live AAC ADTS audio chunks to multiple concurrent subscriber queues.
    Prevents spawning redundant FFmpeg capture instances per web client.
    """

    def __init__(self, max_queue_size: int = 64):
        self.lock = threading.Lock()
        self.subscribers: Set[queue.Queue] = set()
        self.max_queue_size = max_queue_size
        self.is_active = False

    def subscribe(self) -> queue.Queue:
        q = queue.Queue(maxsize=self.max_queue_size)
        with self.lock:
            self.subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue):
        with self.lock:
            self.subscribers.discard(q)

    def broadcast(self, chunk: bytes):
        with self.lock:
            self.is_active = True
            for q in list(self.subscribers):
                try:
                    q.put_nowait(chunk)
                except queue.Full:
                    # Drop oldest to avoid stalling the broadcast loop
                    try:
                        q.get_nowait()
                        q.put_nowait(chunk)
                    except (queue.Empty, queue.Full):
                        pass

    def close(self):
        with self.lock:
            self.is_active = False
            for q in self.subscribers:
                q.put(None)  # Sentinel to terminate subscriber reader loops
            self.subscribers.clear()


def set_wpctl_default_source(node_id: Optional[str]):
    """
    Optionally configures PipeWire default audio source dynamically via wpctl.
    Note: Numeric wpctl node IDs can vary between boots; configuring persistent
    ALSA device names (e.g. 'hw:CARD=...,DEV=0') is recommended.
    """
    if not node_id:
        return
    try:
        subprocess.run(
            ["wpctl", "set-default", str(node_id)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=2.0,
        )
    except Exception:
        pass


def capture_pipe_audio(
    name: str,
    cmd: List[str],
    broadcaster: AudioBroadcaster,
    stop_event: threading.Event,
    log_dir: str = "./logs",
    max_backoff: float = 10.0,
):
    """
    Maintains a single persistent FFmpeg audio capture process per audio source.
    Reads encoded AAC chunks and broadcasts them to all active web listeners.
    Includes automatic restart with backoff if the audio device resets.
    """
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f"audio_{name}.log")
    backoff = 1.0

    while not stop_event.is_set():
        proc = None
        log_file = None
        try:
            log_file = open(log_path, "a")
            log_file.write(f"\n--- Starting audio:{name} at {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
            log_file.flush()
        except OSError:
            log_file = subprocess.DEVNULL

        try:
            print(f"[audio:{name}] Starting FFmpeg: {' '.join(cmd)}", flush=True)
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=log_file,
                bufsize=4096,
                start_new_session=True,
            )

            while not stop_event.is_set():
                chunk = proc.stdout.read(4096) if proc.stdout else b""
                if not chunk:
                    if proc.poll() is not None:
                        print(f"[audio:{name}] FFmpeg exited with code {proc.returncode}. Log: {log_path}", flush=True)
                        break
                    time.sleep(0.01)
                    continue

                broadcaster.broadcast(chunk)
                backoff = 1.0

        except Exception as e:
            print(f"[audio:{name}] Exception in audio thread: {e}", flush=True)
        finally:
            terminate_proc(proc)
            if log_file not in (None, subprocess.DEVNULL):
                try:
                    log_file.close()
                except Exception:
                    pass

        if stop_event.is_set():
            break

        print(f"[audio:{name}] Audio feed interrupted. Retrying in {backoff:.1f}s...", flush=True)
        sleep_until = time.time() + backoff
        while time.time() < sleep_until and not stop_event.is_set():
            time.sleep(0.1)
        backoff = min(backoff * 2.0, max_backoff)

    broadcaster.close()

