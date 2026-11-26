"""
Multi-client HTTP streaming server for MJPEG video and live AAC audio endpoints.
"""

import http.server
import os
import socket
import subprocess
import threading
from typing import Dict, Optional

from .audio import build_ffmpeg_audio_cmd, log_audio_errors, set_wpctl_default_source
from .video import FrameStore, terminate_proc
from .web_ui import generate_dashboard_html


def board_ip() -> str:
    """Discovers the active network IP address of the embedded board."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def restore_terminal():
    """Restores terminal I/O state if altered by subprocess signals."""
    try:
        if os.isatty(0):
            subprocess.run(
                ["stty", "sane"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
    except Exception:
        pass


class StreamHandler(http.server.BaseHTTPRequestHandler):
    """
    HTTP Request Handler serving:
    - /              -> Responsive Web Dashboard
    - /stream/{name} -> Multipart MJPEG live video stream
    - /audio/{name}  -> Sub-process piped AAC ADTS audio stream
    """
    stores: Dict[str, FrameStore] = {}
    audio_cfg: Dict[str, dict] = {}
    stop_event: threading.Event = threading.Event()

    def do_GET(self):
        path = self.path.split("?", 1)[0]

        # 1. Main Dashboard UI
        if path == "/":
            html = generate_dashboard_html(self.stores, self.audio_cfg)
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        # 2. Live MJPEG Video Stream
        if path.startswith("/stream/"):
            name = path.split("/stream/", 1)[1]
            store = self.stores.get(name)
            if store is None:
                self.send_response(404)
                self.end_headers()
                return

            try:
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-cache, private")
                self.end_headers()
                last = 0
                while not self.stop_event.is_set():
                    jpg, seq = store.wait_next(last, timeout=2.0, stop_event=self.stop_event)
                    if jpg is None or seq == last:
                        continue
                    last = seq
                    self.wfile.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(jpg)).encode()
                        + b"\r\n\r\n"
                        + jpg
                        + b"\r\n"
                    )
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return

        # 3. Live AAC Audio Stream
        if path.startswith("/audio/"):
            name = path.split("/audio/", 1)[1]
            cfg = self.audio_cfg.get(name)
            if cfg is None:
                self.send_response(404)
                self.end_headers()
                return

            if cfg.get("wpctl_id"):
                set_wpctl_default_source(cfg["wpctl_id"])

            cmd = build_ffmpeg_audio_cmd(
                cfg["device"],
                rate=cfg["rate"],
                channels=cfg["channels"],
                gain=cfg["gain"],
            )
            proc = None
            try:
                self.send_response(200)
                self.send_header("Content-Type", "audio/aac")
                self.send_header("Cache-Control", "no-cache, no-store")
                self.end_headers()

                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=4096,
                    start_new_session=True,
                )
                err_thread = threading.Thread(
                    target=log_audio_errors,
                    args=(name, proc.stderr, self.stop_event),
                    daemon=True,
                )
                err_thread.start()

                while not self.stop_event.is_set():
                    data = proc.stdout.read(4096) if proc.stdout else b""
                    if not data:
                        break
                    self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                terminate_proc(proc)
            return

        self.send_response(404)
        self.end_headers()

    def log_message(self, format, *args):
        # Silence access logs to preserve high-throughput streaming performance
        pass


class ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """Threading HTTP server allowing immediate port reuse upon restart."""
    allow_reuse_address = True
    daemon_threads = True
