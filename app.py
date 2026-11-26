#!/usr/bin/env python3
"""
Firefly CAM-3576Q38 Dual Camera (MIPI-CSI + USB) & Dual Audio Streaming Platform.
Rockchip RK3576 Octa-Core AIoT Mainboard.
"""

import argparse
import sys
import threading
import time

from streamer.audio import build_ffmpeg_audio_cmd
from streamer.server import (
    ReusableThreadingHTTPServer,
    StreamHandler,
    board_ip,
    restore_terminal,
)
from streamer.video import (
    FrameStore,
    build_ffmpeg_video_cmd,
    capture_pipe_jpeg,
)


def run_stream(sources, resolutions, devices, audio_cfg, args):
    stop_event = threading.Event()
    StreamHandler.stop_event = stop_event
    stores = {n: FrameStore() for n in sources}
    threads = []

    for n in sources:
        w, h = resolutions[n]
        cmd = build_ffmpeg_video_cmd(n, devices[n], w, h, args.fps, rotate_angle=args.mipi_rotate)
        th = threading.Thread(
            target=capture_pipe_jpeg,
            daemon=True,
            args=(n, cmd, stores[n], w, h, stop_event),
        )
        threads.append(th)
        th.start()

    # Wait for initial frames to confirm camera initialization
    deadline = time.time() + 10
    for n in sources:
        stores[n].wait_next(0, timeout=max(0.1, deadline - time.time()), stop_event=stop_event)
    live = [n for n in sources if stores[n].seq > 0]

    if not live:
        stop_event.set()
        restore_terminal()
        sys.exit("Error: No camera produced frames. Check device nodes in /dev/video* or /tmp/cam_*.log")

    StreamHandler.stores = {n: stores[n] for n in live}
    StreamHandler.audio_cfg = audio_cfg

    for n in live:
        s = stores[n]
        print(f"[live:{n}] Video stream ready at /stream/{n} ({s.width}x{s.height} @ {args.fps} FPS)", flush=True)
        print(f"[live:{n}] Audio stream ready at /audio/{n} ({audio_cfg[n]['device']})", flush=True)

    server = ReusableThreadingHTTPServer(("0.0.0.0", args.port), StreamHandler)
    print(f"\n========================================================")
    print(f"🚀 Streaming Web Dashboard active at: http://{board_ip()}:{args.port}/")
    print(f"========================================================\n(Press Ctrl+C to stop)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[shutdown] Terminating streaming threads and closing ports...")
    finally:
        stop_event.set()
        server.server_close()
        for th in threads:
            th.join(timeout=2)
        restore_terminal()
        print("[shutdown] Clean shutdown complete.")


def main():
    parser = argparse.ArgumentParser(
        description="Dual Camera (MIPI-CSI + USB) & Dual Mic Audio Streaming Platform for Rockchip RK3576"
    )
    parser.add_argument("--mipi-device", default="/dev/video11", help="V4L2 device for MIPI-CSI camera")
    parser.add_argument("--usb-device", default="/dev/video25", help="V4L2 device for USB camera")
    parser.add_argument("--mipi-width", type=int, default=1280, help="MIPI frame width (default: 1280)")
    parser.add_argument("--mipi-height", type=int, default=720, help="MIPI frame height (default: 720)")
    parser.add_argument("--usb-width", type=int, default=1280, help="USB frame width (default: 1280)")
    parser.add_argument("--usb-height", type=int, default=720, help="USB frame height (default: 720)")
    parser.add_argument("--mipi-mic", default="default", help="Board ES8311 mic ALSA device")
    parser.add_argument("--usb-mic", default="pipewire", help="Arducam USB mic ALSA/PipeWire device")
    parser.add_argument("--mipi-wpctl-id", default="83", help="PipeWire node ID for ES8311 mic")
    parser.add_argument("--usb-wpctl-id", default="81", help="PipeWire node ID for USB mic")
    parser.add_argument("--mipi-gain", type=float, default=2.0, help="Software audio gain for ES8311")
    parser.add_argument("--usb-gain", type=float, default=1.0, help="Software audio gain for USB mic")
    parser.add_argument("--mipi-rotate", type=int, default=180, choices=[0, 90, 180, 270], help="Sensor rotation")
    parser.add_argument("--fps", type=int, default=30, help="Video capture framerate")
    parser.add_argument("--port", type=int, default=8080, help="Web server HTTP port")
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
            "label": "Board ES8311 Mic",
            "wpctl_id": args.mipi_wpctl_id,
        },
        "usb": {
            "device": args.usb_mic,
            "rate": 16000,
            "channels": 2,
            "gain": args.usb_gain,
            "label": "USB Arducam Mic",
            "wpctl_id": args.usb_wpctl_id,
        },
    }

    run_stream(sources, resolutions, devices, audio_cfg, args)


if __name__ == "__main__":
    main()
