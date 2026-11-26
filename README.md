# Dual-Camera & Audio Streaming Demo (Firefly CAM-3576Q38 / Rockchip RK3576)

[![SoC: Rockchip RK3576](https://img.shields.io/badge/SoC-Rockchip%20RK3576-orange.svg)](https://www.firefly.store/products/cam-3576q38-38mm-mini-single-board-computer?variant=42706334253140)
[![Target: Firefly CAM-3576Q38](https://img.shields.io/badge/Hardware-Firefly%20CAM--3576Q38-blue.svg)](docs/hardware_specs.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python: 3.8+](https://img.shields.io/badge/Python-3.8%2B-blue.svg)](https://www.python.org/)

A lightweight concurrent video and audio streaming demo developed for the **Firefly CAM-3576Q38** ($38\times38\,\text{mm}$) single-board computer powered by the **Rockchip RK3576** octa-core SoC ($4\times\text{Cortex-A72} + 4\times\text{Cortex-A53}$).

Captures and streams in parallel:
* **Dual Video Feeds:** Hardware **MIPI-CSI D-PHY** camera (`/dev/video11`, Sony IMX415 sensor, NV12 raw capture with software rotation) and **USB UVC Arducam** (`/dev/video25`, pass-through copy without re-encoding).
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
│   └── test_streamer.py        # 17 automated unit tests (parsers, concurrency, HTTP routes)
├── docs/
│   └── hardware_specs.md       # Firefly CAM-3576Q38 pinouts & SoC vs. project usage
├── legacy/
│   └── faxriddin_audio_video_stream.py # Original prototype script tested on physical board
├── scripts/
│   └── benchmark.sh            # Empirical CPU and memory profiling utility
├── requirements.txt            # System and runtime prerequisites
├── LICENSE                     # MIT License
└── .gitignore
```

---

## Hardware Prerequisites & Setup

* **Mainboard:** [Firefly CAM-3576Q38](https://www.firefly.store/products/cam-3576q38-38mm-mini-single-board-computer?variant=42706334253140) (Rockchip RK3576 octa-core SBC).
* **Primary Camera:** Sony IMX415 MIPI-CSI camera module connected to J4 40-pin connector (observed as `/dev/video11` via Rockchip ISP).
* **Secondary Camera:** Arducam USB UVC camera with integrated microphone connected via J5 USB expansion wafer (observed as `/dev/video25`).
* **Audio:** On-board analog mic header (MIC1) + USB Arducam microphone.
* **Operating System:** Linux with V4L2 kernel modules, `ffmpeg`, and `pipewire` / `alsa-utils`.

---

## Hardware Testing Status & Measurement Protocol

* **Functional Validation:** Live dual-camera video streaming and audio feeds were verified on a physical Firefly CAM-3576Q38 board with a Sony IMX415 MIPI-CSI module and an Arducam USB camera, confirming parallel delivery to a web browser on the local subnet.
* **Laboratory Benchmarks:** Formal benchmarks (such as systematic latency measurements across network loads and multi-client saturation curves) are pending instrumented testing.
* **Reproducible Profiling:** The shell script [`scripts/benchmark.sh`](scripts/benchmark.sh) is provided to monitor CPU utilization, memory consumption, and process status of the FFmpeg pipelines directly on target Linux hardware.

```bash
# Run the benchmark profiler on the board while streams are active:
bash scripts/benchmark.sh 30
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
The unit test suite runs completely offline without requiring physical camera hardware, validating chunk boundary parsing, single-frame buffer synchronization, multi-subscriber audio broadcasting, and HTTP route status codes:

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

* **Author's Practical Implementation:** Physical hardware test bench setup, camera cabling, device node discovery on Linux (`/dev/video11` via Rockchip ISP driver and `/dev/video25` via UVC), ALSA audio mixer gain tuning, and original prototype script ([`legacy/faxriddin_audio_video_stream.py`](legacy/faxriddin_audio_video_stream.py)).
* **AI Pair-Programming Contributions:** Assisted in refactoring the monolithic script into a modular package (`streamer/`), architecting thread-safe condition variable synchronization (`FrameStore` single-frame buffer and `AudioBroadcaster`), designing the 17 automated unit tests for chunk boundary parsing and process lifecycle, and crafting the dark-mode HTML5 dashboard.
* **Scope & Intent:** This repository is an embedded systems engineering demonstration showing concurrent sensor ingestion and low-overhead network streaming on the Rockchip RK3576 processor.

---

## License
MIT License (see [LICENSE](LICENSE)).
