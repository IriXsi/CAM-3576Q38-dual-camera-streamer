"""
Multi-client HTTP streaming server for MJPEG video and live AAC audio endpoints.
Features shared multi-subscriber audio broadcasting and token-based access control.
"""

import http.server
import queue
import socket
import threading
import urllib.parse
from typing import Dict, Optional

from .audio import AudioBroadcaster
from .video import FrameStore
from .web_ui import generate_dashboard_html

# Minimal 1x1 gray JPEG placeholder served when a camera is offline
OFFLINE_JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    b"\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c"
    b"\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c"
    b"\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342\xff\xc0\x00\x0b\x08\x00\x01"
    b"\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01"
    b"\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08"
    b"\t\n\x0b\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x80\xff\xd9"
)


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


class StreamHandler(http.server.BaseHTTPRequestHandler):
    """
    HTTP Request Handler serving:
    - /              -> Responsive Web Dashboard
    - /stream/{name} -> Multipart MJPEG live video stream
    - /audio/{name}  -> Broadcast-piped AAC ADTS audio stream
    """
    stores: Dict[str, FrameStore] = {}
    broadcasters: Dict[str, AudioBroadcaster] = {}
    audio_cfg: Dict[str, dict] = {}
    stop_event: threading.Event = threading.Event()
    auth_token: Optional[str] = None

    def _is_authenticated(self, query_params: dict) -> bool:
        if not self.auth_token:
            return True
        token = query_params.get("token", [None])[0]
        if token == self.auth_token:
            return True
        auth_hdr = self.headers.get("Authorization", "")
        if auth_hdr.startswith("Bearer ") and auth_hdr[7:] == self.auth_token:
            return True
        return False

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        # Check authentication if token is configured
        if not self._is_authenticated(query):
            self.send_response(401)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"401 Unauthorized: Valid authentication token required.\n")
            return

        # 1. Main Dashboard UI
        if path == "/":
            html = generate_dashboard_html(self.stores, self.audio_cfg, auth_token=self.auth_token)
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
                    jpg, seq, is_online = store.wait_next(last, timeout=2.0, stop_event=self.stop_event)
                    if jpg is None or seq == last:
                        continue
                    last = seq
                    frame_bytes = jpg if is_online else OFFLINE_JPEG
                    self.wfile.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(frame_bytes)).encode()
                        + b"\r\n\r\n"
                        + frame_bytes
                        + b"\r\n"
                    )
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return

        # 3. Live Broadcast AAC Audio Stream
        if path.startswith("/audio/"):
            name = path.split("/audio/", 1)[1]
            broadcaster = self.broadcasters.get(name)
            if broadcaster is None:
                self.send_response(404)
                self.end_headers()
                return

            audio_queue = broadcaster.subscribe()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "audio/aac")
                self.send_header("Cache-Control", "no-cache, no-store")
                self.end_headers()

                while not self.stop_event.is_set():
                    try:
                        chunk = audio_queue.get(timeout=1.0)
                    except queue.Empty:
                        continue
                    if chunk is None:
                        break
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                broadcaster.unsubscribe(audio_queue)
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

