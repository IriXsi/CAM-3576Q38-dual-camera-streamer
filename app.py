#!/usr/bin/env python3
"""
Firefly CAM-3576Q38 Dual Camera (MIPI-CSI + USB) & Dual Audio Streaming Demo.
Rockchip RK3576 Octa-Core Embedded SBC.
"""

import argparse
import os
import sys
import threading
import time

from streamer.audio import (
    AudioBroadcaster,
    build_ffmpeg_audio_cmd,
    capture_pipe_audio,
    set_wpctl_default_source,
)
from streamer.server import (
    ReusableThreadingHTTPServer,
    StreamHandler,
    board_ip,
)
from streamer.video import (
    FrameStore,
    build_ffmpeg_video_cmd,
    capture_pipe_jpeg,
)


def run_stream(sources, resolutions, devices, audio_cfg, args):
    stop_event = threading.Event()
    StreamHandler.stop_event = stop_event
    StreamHandler.auth_token = args.token

    stores = {n: FrameStore() for n in sources}
    broadcasters = {n: AudioBroadcaster() for n in sources}
    threads = []

    # 1. Start video capture threads
    for n in sources:
        w, h = resolutions[n]
        cmd = build_ffmpeg_video_cmd(
            n,
            devices[n],
            w,
            h,
            args.fps,
            rotate_angle=args.mipi_rotate,
            encoder=args.encoder,
        )
        th = threading.Thread(
            target=capture_pipe_jpeg,
            daemon=True,
            args=(n, cmd, stores[n], w, h, stop_event),
            kwargs={"log_dir": args.log_dir},
        )
        threads.append(th)
        th.start()

    # 2. Start audio capture threads
    for n in sources:
        cfg = audio_cfg[n]
        if cfg.get("wpctl_id"):
            set_wpctl_default_source(cfg["wpctl_id"])

        cmd = build_ffmpeg_audio_cmd(
            cfg["device"],
            rate=cfg["rate"],
            channels=cfg["channels"],
            gain=cfg["gain"],
        )
        th = threading.Thread(
            target=capture_pipe_audio,
            daemon=True,
            args=(n, cmd, broadcasters[n], stop_event),
            kwargs={"log_dir": args.log_dir},
        )
        threads.append(th)
        th.start()

    # Wait briefly for initial video frames to confirm camera detection
    deadline = time.time() + 5.0
    for n in sources:
        stores[n].wait_next(0, timeout=max(0.1, deadline - time.time()), stop_event=stop_event)

    live_video = [n for n in sources if stores[n].seq > 0 and stores[n].is_online]
    if not live_video:
        print("[warning] No physical cameras detected initial frames yet. Service will remain running with auto-retry.", flush=True)

    # Expose all configured stores so offline cameras show 'OFFLINE' on the dashboard
    StreamHandler.stores = stores
    StreamHandler.broadcasters = broadcasters
    StreamHandler.audio_cfg = audio_cfg

    for n in sources:
        s = stores[n]
        state = "ONLINE" if s.is_online else "CONNECTING / OFFLINE"
        print(f"[{n}] Video feed: /stream/{n} ({resolutions[n][0]}x{resolutions[n][1]} @ {args.fps} FPS) [{state}]", flush=True)
        print(f"[{n}] Audio feed: /audio/{n} ({audio_cfg[n]['device']})", flush=True)

    server = ReusableThreadingHTTPServer((args.bind, args.port), StreamHandler)
    access_host = board_ip() if args.bind == "0.0.0.0" else args.bind
    token_suffix = f"?token={args.token}" if args.token else ""

    print(f"\n========================================================")
    print(f"Streaming Web Console: http://{access_host}:{args.port}/{token_suffix}")
    if args.bind == "0.0.0.0":
        print(f"[security warning] Bound to 0.0.0.0 (all interfaces). Use --bind 127.0.0.1 or set --token for protection.")
    print(f"========================================================\n(Press Ctrl+C to stop)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[shutdown] Terminating streaming threads and closing server...")
    finally:
        stop_event.set()
        server.server_close()
        for b in broadcasters.values():
            b.close()
        for th in threads:
            th.join(timeout=1.5)
        print("[shutdown] Clean shutdown complete.")


def main():
    parser = argparse.ArgumentParser(
        description="Dual Camera (MIPI-CSI + USB) & Dual Mic Streaming Demo for Rockchip RK3576"
    )
    parser.add_argument("--mipi-device", default="/dev/video11", help="V4L2 device for MIPI-CSI camera")
    parser.add_argument("--usb-device", default="/dev/video25", help="V4L2 device for USB camera")
    parser.add_argument("--mipi-width", type=int, default=1280, help="MIPI frame width (default: 1280)")
    parser.add_argument("--mipi-height", type=int, default=720, help="MIPI frame height (default: 720)")
    parser.add_argument("--usb-width", type=int, default=1280, help="USB frame width (default: 1280)")
    parser.add_argument("--usb-height", type=int, default=720, help="USB frame height (default: 720)")
    parser.add_argument("--mipi-mic", default="default", help="Board ES8311 mic ALSA device (e.g. 'hw:CARD=rockchipes8311,DEV=0')")
    parser.add_argument("--usb-mic", default="pipewire", help="USB mic ALSA/PipeWire device")
    parser.add_argument("--mipi-wpctl-id", default=None, help="Optional PipeWire node ID for ES8311 mic (varies per boot)")
    parser.add_argument("--usb-wpctl-id", default=None, help="Optional PipeWire node ID for USB mic (varies per boot)")
    parser.add_argument("--mipi-gain", type=float, default=2.0, help="Software audio gain for ES8311")
    parser.add_argument("--usb-gain", type=float, default=1.0, help="Software audio gain for USB mic")
    parser.add_argument("--mipi-rotate", type=int, default=180, choices=[0, 90, 180, 270], help="Sensor rotation")
    parser.add_argument("--fps", type=int, default=30, help="Video capture framerate")
    parser.add_argument("--encoder", default="mjpeg", choices=["mjpeg", "h264_rkmpp"], help="MIPI video encoder")
    parser.add_argument("--bind", default="0.0.0.0", help="IP address to bind HTTP server (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8080, help="Web server HTTP port (default: 8080)")
    parser.add_argument("--token", default=None, help="Optional authentication token required for stream endpoints")
    parser.add_argument("--log-dir", default="./logs", help="Directory path to store FFmpeg logs")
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
