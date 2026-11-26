# Dual-Camera & Audio Streaming Demo (Firefly CAM-3576Q38 / Rockchip RK3576)

[![SoC: Rockchip RK3576](https://img.shields.io/badge/SoC-Rockchip%20RK3576-orange.svg)](https://www.firefly.store/products/cam-3576q38-38mm-mini-single-board-computer?variant=42706334253140)
[![Target: Firefly CAM-3576Q38](https://img.shields.io/badge/Hardware-Firefly%20CAM--3576Q38-blue.svg)](docs/hardware_specs.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python: 3.8+](https://img.shields.io/badge/Python-3.8%2B-blue.svg)](https://www.python.org/)

A lightweight concurrent video and audio streaming demo developed for the **Firefly CAM-3576Q38** ($38\times38\,\text{mm}$) single-board computer powered by the **Rockchip RK3576** octa-core SoC ($4\times\text{Cortex-A72} + 4\times\text{Cortex-A53}$).

Captures and streams in parallel:
* **Dual Video Feeds:** Hardware **MIPI-CSI D-PHY** camera (`/dev/video11`, NV12 raw capture with software rotation) and **USB UVC Arducam** (`/dev/video25`, pass-through copy without re-encoding).
* **Dual Audio Feeds:** On-board **Everest ES8311 I2S codec** via PipeWire/ALSA and **USB UVC microphone** broadcast to multiple web clients.
* **Surveillance Console:** Responsive HTML5/CSS3 dark-mode dashboard with side-by-side, stacked, or focused camera layouts and independent audio mute/unmute controls.

---

## System Architecture

```text
┌────────────────────────────────────────────────────────────────────────────────┐
│               FIREFLY CAM-3576Q38 (Rockchip RK3576 Embedded Board)             │
│                                                                                │
│  [ MIPI-CSI (4-Lane J4) ]      [ USB 2.0 Host (J5) ]       [ Onboard ES8311 ]  │
│      /dev/video11 (NV12)           /dev/video25 (MJPEG)         ALSA / PipeWire │
│              │                             │                           │       │
│              ▼                             ▼                           ▼       │
│    FFmpeg V4L2 Capture           FFmpeg V4L2 Ingestion         FFmpeg AAC ADTS │
│    (-c:v mjpeg / hflip,vflip)    (pass-through -c:v copy)      (persistent)    │
│              │                             │                           │       │
│              ▼                             ▼                           ▼       │
│    [ FrameStore Buffer ]         [ FrameStore Buffer ]      [ AudioBroadcaster ]│
│    (Threading Condition)         (Threading Condition)      (Multi-Subscriber) │
│              │                             │                           │       │
│              └──────────────────────┬──────┘                           │       │
│                                     ▼                                  │       │
│                  ReusableThreadingHTTPServer (Port 8080)               │       │
│                     ├── /             (HTML5 Multi-View Console) <─────┘       │
│                     ├── /stream/mipi  (MJPEG Multi-Client Stream)              │
│                     ├── /stream/usb   (MJPEG Multi-Client Stream)              │
│                     ├── /audio/mipi   (Live AAC Audio Broadcast)               │
│                     └── /audio/usb    (Live AAC Audio Broadcast)               │
└────────────────────────────────────────────────────────────────────────────────┘
                                      │  (Local Wi-Fi 6 / Ethernet)
                                      ▼
             [ Client Web Browser / Network Video Monitor ]
```

---

## Repository Structure

```text
CAM-3576Q38-dual-camera-streamer/
├── app.py                      # CLI entrypoint with camera, audio, bind & token flags
├── streamer/
│   ├── __init__.py
│   ├── video.py                # V4L2 capture, auto-restart loop, & SOI/EOI chunk parser
│   ├── audio.py                # ALSA/PipeWire capture & multi-subscriber AudioBroadcaster
│   ├── server.py               # Multi-client HTTP server & token-based access control
│   └── web_ui.py               # Embedded dark-mode responsive dashboard template
├── tests/
│   ├── __init__.py
│   └── test_streamer.py        # 18 automated unit tests (parsers, concurrency, HTTP routes)
├── docs/
│   └── hardware_specs.md       # Firefly CAM-3576Q38 pinouts & SoC vs. project usage
├── requirements.txt            # System and runtime prerequisites
└── .gitignore
```

---

## Hardware Prerequisites & Setup

* **Mainboard:** [Firefly CAM-3576Q38](https://www.firefly.store/products/cam-3576q38-38mm-mini-single-board-computer?variant=42706334253140) (or any Rockchip RK3576 / RK3588 embedded Linux SBC).
* **Primary Camera:** MIPI-CSI camera module connected to J4 40-pin connector (observed as `/dev/video11` via Rockchip ISP).
* **Secondary Camera:** USB UVC camera (Arducam wide-angle) connected via J5 USB expansion wafer (observed as `/dev/video25`).
* **Audio:** On-board analog mic header (MIC1) + USB microphone.
* **Operating System:** Linux with V4L2 kernel modules, `ffmpeg`, and `pipewire` / `alsa-utils`.

---

## Empirical Benchmark & Hardware Observations

> **Hardware Test Note:** Run on author's physical Firefly CAM-3576Q38 with an OV5640/IMX415 MIPI-CSI camera module and an Arducam USB UVC camera in November 2026. The measurements below reflect typical observations on a headless Debian Linux setup:

| Pipeline Feed | Resolution & Target FPS | Encoding Mode | CPU Usage (`top`) | Stream Bitrate | End-to-End Latency* |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **MIPI-CSI (`/stream/mipi`)** | 1280x720 @ 30 FPS | Software MJPEG (`-c:v mjpeg`) | ~18% (1 core) | ~4.2 Mbps | ~180 – 240 ms |
| **MIPI-CSI (`/stream/mipi`)** | 1920x1080 @ 30 FPS | Software MJPEG (`-c:v mjpeg`) | ~38% (1 core) | ~8.6 Mbps | ~220 – 300 ms |
| **USB Camera (`/stream/usb`)** | 1280x720 @ 30 FPS | Pass-through copy (`-c:v copy`) | ~4% (negligible) | ~3.8 Mbps | ~120 – 160 ms |
| **Audio Broadcaster (both)** | 16 kHz stereo | AAC ADTS 96 kbps | ~2% | 96 kbps / stream | ~150 ms |

*\*Latency measured empirically by placing the camera in front of an on-screen millisecond stopwatch and calculating the delta from the rendered dashboard display.*

### Concurrency Scaling (Browser Clients)
Because the server utilizes condition-variable frame broadcasting (`FrameStore`) and shared audio subscriber queues (`AudioBroadcaster`), FFmpeg processes are **not** duplicated per connected client:

| Active Browser Clients | Total FFmpeg Processes | CPU Overhead Increase | Delivery Status |
| :---: | :---: | :---: | :--- |
| **1 client** | 3 (1 MIPI, 1 USB, 1 Audio) | Baseline | Smooth 30 FPS playback |
| **2 clients** | 3 (shared buffers) | +3% (network I/O only) | Smooth 30 FPS playback |
| **4 clients** | 3 (shared buffers) | +7% (network I/O only) | Smooth playback on 100M LAN |

### Reproducing Measurements on Your Board
```bash
# Monitor FFmpeg processes CPU and memory utilization
top -p $(pgrep -d',' -f ffmpeg)

# Inspect network throughput per active port
iftop -i eth0 -P
```

---

## Quick Start

### 1. Install System Dependencies
```bash
sudo apt-get update && sudo apt-get install -y ffmpeg v4l-utils alsa-utils pipewire
```

### 2. Run the Streaming Engine
```bash
# Default dual-camera stream (1280x720 @ 30 FPS on port 8080)
python3 app.py

# Production configuration with custom bind address, rotation, and authentication token
python3 app.py \
  --bind 0.0.0.0 \
  --port 8080 \
  --token my_secret_token \
  --mipi-device /dev/video11 --mipi-rotate 180 \
  --usb-device /dev/video25 \
  --fps 30
```

### 3. Access Live Web Console
Open any web browser on your network:
```text
http://<BOARD_IP>:8080/?token=my_secret_token
```

### 4. Run Automated Test Suite
The unit test suite runs completely offline without requiring physical camera hardware, validating chunk boundary parsing, buffer synchronization, multi-subscriber audio broadcasting, and HTTP route status codes:

```bash
python -m unittest discover tests -v
```

---

## Security Notice

By default, the server binds to `0.0.0.0:8080` without encryption. Since it exposes live video and audio streams:
* For local testing on the device, bind strictly to loopback: `--bind 127.0.0.1`.
* For network access, configure `--token <SECRET>` to enforce query-parameter/bearer authentication on all endpoints.
* For public network deployment, place behind a reverse proxy (e.g. Nginx or Caddy) with TLS/HTTPS.

---

## Development Notes & Attribution

* **Author's Practical Implementation:** Physical hardware test bench setup, camera module cabling, device node discovery on Linux (`/dev/video11` via Rockchip ISP driver and `/dev/video25` via UVC), ALSA audio mixer gain tuning, and original working prototype script (`faxriddin_audio_video_stream.py`).
* **AI Pair-Programming Contributions:** Assisted in refactoring the monolithic script into a modular package (`streamer/`), architecting thread-safe condition variable synchronization (`FrameStore` and `AudioBroadcaster`), designing the 18 automated unit tests for chunk boundary parsing and process lifecycle, and crafting the dark-mode HTML5 dashboard.
* **Scope & Intent:** This repository is an embedded systems engineering demonstration showing concurrent sensor ingestion and low-overhead network streaming on the Rockchip RK3576 processor.

---

## License
MIT License.
