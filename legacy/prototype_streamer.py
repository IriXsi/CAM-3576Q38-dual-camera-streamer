#!/usr/bin/env python3
"""
Dual Camera (MIPI CSI + USB Arducam) + Dual Mic Audio Web Platform (FFmpeg)
- Endpoints:
    /            -> Web UI (Auto-start dual audio + per-camera Mute/Unmute buttons)
    /stream/mipi -> Live MJPEG video (/dev/video11)
    /stream/usb  -> Live MJPEG video (/dev/video25 MJPEG)
    /audio/mipi  -> Live AAC audio stream (default / PipeWire -> board ES8311 mic)
    /audio/usb   -> Live AAC audio stream (pipewire -> Arducam built-in mic)
"""

import argparse
import http.server
import os
import signal
import socket
import subprocess
import sys
import threading
import time

stop_event = threading.Event()


def board_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "192.168.2.96"


def restore_terminal():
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


def set_wpctl_default_source(node_id):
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


def build_ffmpeg_video_cmd(name, device, width, height, fps, rotate_angle=180):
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


def build_ffmpeg_audio_cmd(alsa_device, rate=16000, channels=2, gain=1.0):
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


class FrameStore:
    def __init__(self):
        self.cond = threading.Condition()
        self.jpeg = None
        self.seq = 0
        self.width = 0
        self.height = 0
        self.fps = 0.0

    def publish(self, jpeg, width, height, fps):
        with self.cond:
            self.jpeg = jpeg
            self.width = width
            self.height = height
            self.fps = fps
            self.seq += 1
            self.cond.notify_all()

    def wait_next(self, last_seq, timeout=2.0):
        with self.cond:
            self.cond.wait_for(lambda: self.seq != last_seq or stop_event.is_set(), timeout)
            return self.jpeg, self.seq


def terminate_proc(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except Exception:
        proc.terminate()

    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGKILL)
        except Exception:
            proc.kill()
        try:
            proc.wait(timeout=1)
        except Exception:
            pass


def capture_pipe_jpeg(name, cmd, store, width, height):
    SOI = b"\xff\xd8"
    EOI = b"\xff\xd9"
    log_path = f"/tmp/cam_{name}.log"
    proc = None

    with open(log_path, "w") as log_file:
        print(f"[capture:{name}] Starting ffmpeg video: {' '.join(cmd)}", flush=True)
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

        try:
            while not stop_event.is_set():
                chunk = proc.stdout.read(131072) if proc.stdout else b""
                if not chunk:
                    if proc.poll() is not None:
                        print(f"[capture:{name}] ffmpeg exited (code {proc.returncode}). Check {log_path}", flush=True)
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


def log_audio_errors(name, stderr_pipe):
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


class StreamHandler(http.server.BaseHTTPRequestHandler):
    stores = {}
    audio_cfg = {}

    def do_GET(self):
        path = self.path.split("?", 1)[0]

        if path == "/":
            panels = "".join(
                f"<div class='panel' id='panel-{name}'>"
                f"  <div class='panel-header'>"
                f"    <span class='cam-name'>{name.upper()} ({self.audio_cfg[name]['label']})</span>"
                f"    <span class='cam-meta'>{store.width}x{store.height} @ {store.fps:.1f} FPS</span>"
                f"  </div>"
                f"  <div class='viewport'>"
                f"    <img src='/stream/{name}' class='stream-img' alt='{name}' />"
                f"  </div>"
                f"  <div class='audio-bar'>"
                f"    <button class='btn mute-btn' id='mute-{name}' onclick=\"toggleMute('{name}')\">Mute</button>"
                f"    <audio id='aud-{name}' src='/audio/{name}' controls autoplay playsinline></audio>"
                f"    <span id='astat-{name}' class='astat'>Starting...</span>"
                f"  </div>"
                f"</div>"
                for name, store in self.stores.items()
            )

            html = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Dual Camera + Voice Stream (FFmpeg)</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: 100vw; height: 100vh; overflow: hidden;
      background: #0d0d0d; color: #eee;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .app {{ display: flex; flex-direction: column; width: 100vw; height: 100vh; }}
    .topbar {{
      height: 44px; background: #181818; border-bottom: 1px solid #282828;
      display: flex; align-items: center; justify-content: space-between; padding: 0 16px; gap: 8px;
    }}
    .title {{ font-size: 13px; font-weight: 700; color: #00ff88; }}
    .btn-group {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .btn {{
      background: #252525; border: 1px solid #383838; color: #ccc;
      padding: 4px 10px; border-radius: 4px; font-size: 12px; cursor: pointer;
    }}
    .btn:hover, .btn.active {{ background: #00ff88; color: #000; font-weight: 600; }}
    .btn.muted {{ background: #b91c1c; border-color: #ef4444; color: #fff; font-weight: 600; }}
    .container {{ flex: 1; display: flex; flex-direction: row; min-height: 0; padding: 8px; gap: 8px; }}
    .panel {{
      flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0;
      background: #141414; border: 1px solid #282828; border-radius: 6px; overflow: hidden;
    }}
    .panel-header {{
      height: 34px; padding: 0 12px; background: #1c1c1c; border-bottom: 1px solid #2a2a2a;
      display: flex; justify-content: space-between; align-items: center; font-size: 12px; font-weight: 600;
    }}
    .cam-name {{ color: #00ff88; }}
    .cam-meta {{ color: #888; font-size: 12px; }}
    .viewport {{
      flex: 1; min-height: 0; min-width: 0; display: flex;
      align-items: center; justify-content: center; background: #000;
    }}
    .stream-img {{ max-width: 100%; max-height: 100%; width: auto; height: auto; object-fit: contain; display: block; }}
    .audio-bar {{
      padding: 6px 10px; background: #191919; border-top: 1px solid #282828;
      display: flex; align-items: center; gap: 8px;
    }}
    .mute-btn {{ min-width: 72px; text-align: center; }}
    audio {{ flex: 1; height: 28px; }}
    .astat {{ font-size: 11px; color: #94a3b8; white-space: nowrap; }}
  </style>
</head>
<body>
  <div class="app">
    <div class="topbar">
      <div class="title">DUAL CAMERA + VOICE STREAM (FFMPEG)</div>
      <div class="btn-group">
        <button class="btn active" id="btn-side" onclick="setLayout('side')">Side-by-Side</button>
        <button class="btn" id="btn-stack" onclick="setLayout('stack')">Top &amp; Bottom</button>
        <button class="btn" id="btn-mipi" onclick="setLayout('mipi')">MIPI Only</button>
        <button class="btn" id="btn-usb" onclick="setLayout('usb')">USB Only</button>
        <button class="btn" onclick="startAllAudio()">Restart Audio</button>
        <button class="btn" onclick="stopAllAudio()">Stop All Audio</button>
      </div>
    </div>
    <div class="container" id="cam-container">{panels}</div>
  </div>
  <script>
    function setLayout(mode) {{
      const c = document.getElementById('cam-container');
      const pMipi = document.getElementById('panel-mipi');
      const pUsb = document.getElementById('panel-usb');
      document.querySelectorAll('.topbar .btn').forEach(b => b.classList.remove('active'));
      if (mode === 'side') {{
        c.style.flexDirection = 'row';
        if (pMipi) pMipi.style.display = 'flex';
        if (pUsb) pUsb.style.display = 'flex';
        document.getElementById('btn-side').classList.add('active');
      }} else if (mode === 'stack') {{
        c.style.flexDirection = 'column';
        if (pMipi) pMipi.style.display = 'flex';
        if (pUsb) pUsb.style.display = 'flex';
        document.getElementById('btn-stack').classList.add('active');
      }} else if (mode === 'mipi') {{
        if (pMipi) pMipi.style.display = 'flex';
        if (pUsb) pUsb.style.display = 'none';
        document.getElementById('btn-mipi').classList.add('active');
      }} else if (mode === 'usb') {{
        if (pMipi) pMipi.style.display = 'none';
        if (pUsb) pUsb.style.display = 'flex';
        document.getElementById('btn-usb').classList.add('active');
      }}
    }}

    function updateMuteButton(name) {{
      const aud = document.getElementById('aud-' + name);
      const btn = document.getElementById('mute-' + name);
      const st = document.getElementById('astat-' + name);
      if (!aud || !btn) return;
      if (aud.muted) {{
        btn.textContent = 'Unmute';
        btn.classList.add('muted');
        if (st) st.textContent = 'Muted';
      }} else {{
        btn.textContent = 'Mute';
        btn.classList.remove('muted');
        if (st && !aud.paused) st.textContent = 'Playing';
      }}
    }}

    function toggleMute(name) {{
      const aud = document.getElementById('aud-' + name);
      if (!aud) return;
      aud.muted = !aud.muted;
      if (!aud.muted && aud.paused) {{
        aud.play().catch(() => {{}});
      }}
      updateMuteButton(name);
    }}

    function hookAudio(name) {{
      const aud = document.getElementById('aud-' + name);
      const st = document.getElementById('astat-' + name);
      if (!aud || !st) return;
      aud.addEventListener('playing', () => {{
        st.textContent = aud.muted ? 'Muted' : 'Playing';
        updateMuteButton(name);
      }});
      aud.addEventListener('pause', () => st.textContent = 'Paused');
      aud.addEventListener('waiting', () => st.textContent = 'Buffering...');
      aud.addEventListener('volumechange', () => updateMuteButton(name));
      aud.addEventListener('error', () => st.textContent = 'Audio error (check board log)');
    }}

    function autoStartAudio() {{
      ['mipi', 'usb'].forEach(name => {{
        const aud = document.getElementById('aud-' + name);
        const st = document.getElementById('astat-' + name);
        if (!aud) return;
        aud.muted = false;
        updateMuteButton(name);
        aud.play().catch(() => {{
          if (st) st.textContent = 'Click anywhere to enable audio';
        }});
      }});
    }}

    function startAllAudio() {{
      ['mipi', 'usb'].forEach(name => {{
        const aud = document.getElementById('aud-' + name);
        if (!aud) return;
        aud.src = '/audio/' + name + '?t=' + Date.now();
        aud.muted = false;
        updateMuteButton(name);
        aud.play().catch(() => {{}});
      }});
    }}

    function stopAllAudio() {{
      document.querySelectorAll('audio').forEach(a => {{
        a.pause();
      }});
    }}

    hookAudio('mipi');
    hookAudio('usb');

    window.addEventListener('DOMContentLoaded', () => {{
      autoStartAudio();
      // Fallback: if browser blocks autoplay until user gesture, start both on first click
      const unlock = () => {{
        ['mipi', 'usb'].forEach(name => {{
          const aud = document.getElementById('aud-' + name);
          if (aud && aud.paused) {{
            aud.play().catch(() => {{}});
          }}
        }});
        document.removeEventListener('click', unlock);
      }};
      document.addEventListener('click', unlock);
    }});
  </script>
</body>
</html>""".encode("utf-8")

            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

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
                while not stop_event.is_set():
                    jpg, seq = store.wait_next(last)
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

        if path.startswith("/audio/"):
            name = path.split("/audio/", 1)[1]
            cfg = self.audio_cfg.get(name)
            if cfg is None:
                self.send_response(404)
                self.end_headers()
                return

            if cfg.get("wpctl_id"):
                set_wpctl_default_source(cfg["wpctl_id"])

            cmd = build_ffmpeg_audio_cmd(cfg["device"], rate=cfg["rate"], channels=cfg["channels"], gain=cfg["gain"])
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
                err_thread = threading.Thread(target=log_audio_errors, args=(name, proc.stderr), daemon=True)
                err_thread.start()

                while not stop_event.is_set():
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
        pass


class ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def run_stream(sources, resolutions, devices, audio_cfg, args):
    stores = {n: FrameStore() for n in sources}
    threads = []

    for n in sources:
        w, h = resolutions[n]
        cmd = build_ffmpeg_video_cmd(n, devices[n], w, h, args.fps, rotate_angle=args.mipi_rotate)
        th = threading.Thread(
            target=capture_pipe_jpeg,
            daemon=True,
            args=(n, cmd, stores[n], w, h),
        )
        threads.append(th)
        th.start()

    deadline = time.time() + 10
    for n in sources:
        stores[n].wait_next(0, timeout=max(0.1, deadline - time.time()))
    live = [n for n in sources if stores[n].seq > 0]
    if not live:
        stop_event.set()
        restore_terminal()
        sys.exit("No camera produced frames. Check logs in /tmp/cam_*.log")

    StreamHandler.stores = {n: stores[n] for n in live}
    StreamHandler.audio_cfg = audio_cfg
    for n in live:
        s = stores[n]
        print(f"[live:{n}] Video stream ready at /stream/{n} ({s.width}x{s.height}), audio at /audio/{n}", flush=True)

    server = ReusableThreadingHTTPServer(("0.0.0.0", args.port), StreamHandler)
    print(f"[http] Serving at http://{board_ip()}:{args.port}/ (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.server_close()
        for th in threads:
            th.join(timeout=2)
        restore_terminal()


def main():
    parser = argparse.ArgumentParser(description="Dual Camera + Voice Streamer via FFmpeg")
    parser.add_argument("--mipi-device", default="/dev/video11")
    parser.add_argument("--usb-device", default="/dev/video25")
    parser.add_argument("--mipi-width", type=int, default=1280)
    parser.add_argument("--mipi-height", type=int, default=720)
    parser.add_argument("--usb-width", type=int, default=1280)
    parser.add_argument("--usb-height", type=int, default=720)
    parser.add_argument("--mipi-mic", default="default", help="Board ES8311 mic via PipeWire/ALSA default")
    parser.add_argument("--usb-mic", default="pipewire", help="Arducam built-in mic via PipeWire")
    parser.add_argument("--mipi-wpctl-id", default="83", help="PipeWire source ID for MIPI/board mic")
    parser.add_argument("--usb-wpctl-id", default="81", help="PipeWire source ID for USB/Arducam mic")
    parser.add_argument("--mipi-gain", type=float, default=2.0)
    parser.add_argument("--usb-gain", type=float, default=1.0)
    parser.add_argument("--mipi-rotate", type=int, default=180, choices=[0, 90, 180, 270])
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    sources = ["mipi", "usb"]
    resolutions = {
        "mipi": (args.mipi_width, args.mipi_height),
        "usb": (args.usb_width, args.usb_height),
    }
    devices = {"mipi": args.mipi_device, "usb": args.usb_device}
    audio_cfg = {
        "mipi": {
            "device": args.mipi_mic,
            "rate": 16000,
            "channels": 2,
            "gain": args.mipi_gain,
            "label": args.mipi_mic,
            "wpctl_id": args.mipi_wpctl_id,
        },
        "usb": {
            "device": args.usb_mic,
            "rate": 16000,
            "channels": 2,
            "gain": args.usb_gain,
            "label": args.usb_mic,
            "wpctl_id": args.usb_wpctl_id,
        },
    }

    run_stream(sources, resolutions, devices, audio_cfg, args)


if __name__ == "__main__":
    main()