# Embedded Dual-Camera & Audio Streaming Platform (Rockchip RK3576)

[![Platform: Rockchip RK3576](https://img.shields.io/badge/SoC-Rockchip%20RK3576-orange.svg)](https://www.firefly.store/products/cam-3576q38-38mm-mini-single-board-computer?variant=42706334253140)
[![Target: Firefly CAM-3576Q38](https://img.shields.io/badge/Hardware-Firefly%20CAM--3576Q38-blue.svg)](docs/hardware_specs.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Tests: Passing](https://img.shields.io/badge/Tests-7%2F7%20Passed-brightgreen.svg)](tests/)

A lightweight, low-latency concurrent video and audio streaming platform developed for the **Firefly CAM-3576Q38** ($38\times38\,\text{mm}$) AIoT single-board computer powered by the **Rockchip RK3576** octa-core processor ($4\times\text{Cortex-A72} + 4\times\text{Cortex-A53}$).

Simultaneously captures, synchronizes, and streams:
* **Dual Video Feeds:** Hardware **MIPI-CSI D-PHY** camera (`/dev/video11`, NV12 with orientation control) and **USB UVC Arducam** (`/dev/video25`, zero-copy MJPEG).
* **Dual Independent Audio Channels:** On-board **ES8311 I2S codec** via PipeWire/ALSA and **USB UVC microphone** array with software gain leveling.
* **Embedded Surveillance Console:** Responsive HTML5/CSS3 dark-mode dashboard with side-by-side, stacked, or focused camera layouts and independent audio mute/unmute controls.

---

## System Architecture

```text
┌────────────────────────────────────────────────────────────────────────────────┐
│               FIREFLY CAM-3576Q38 (Rockchip RK3576 AIoT Board)                 │
│                                                                                │
│  [ MIPI-CSI (4-Lane J4) ]      [ USB 2.0 Host (J5) ]       [ Onboard ES8311 ]  │
│      /dev/video11 (NV12)           /dev/video25 (MJPEG)         ALSA / PipeWire │
│              │                             │                           │       │
│              ▼                             ▼                           ▼       │
│    FFmpeg V4L2 Ingestion         FFmpeg V4L2 Zero-Copy         FFmpeg AAC Pipe │
│    (FPS / Rotation Filter)       (Pass-Through Buffer)         (Volume / ADTS) │
│              │                             │                           │       │
│              ▼                             ▼                           ▼       │
│    [ FrameStore Engine ]         [ FrameStore Engine ]        [ Live Audio ]   │
│    (Thread Condition Sync)       (Thread Condition Sync)       (/audio/mipi)   │
│              │                             │                   (/audio/usb)    │
│              └──────────────────────┬──────┘                           │       │
│                                     ▼                                  │       │
│                  ReusableThreadingHTTPServer (Port 8080)               │       │
│                     ├── /             (HTML5 Multi-View Console) <─────┘       │
│                     ├── /stream/mipi  (MJPEG Multi-Client Stream)              │
│                     └── /stream/usb   (MJPEG Multi-Client Stream)              │
└────────────────────────────────────────────────────────────────────────────────┘
                                      │  (Wi-Fi 6 / 100M Ethernet)
                                      ▼
             [ Client Web Browser / Security NVR / Fleet Dashboard ]
```

---

## Repository Structure

```text
rk3576-dual-camera-streamer/
├── app.py                      # Main entry point with CLI configuration
├── streamer/
│   ├── __init__.py
│   ├── video.py                # V4L2/MIPI/USB FFmpeg ingestion & FrameStore buffer
│   ├── audio.py                # ALSA/PipeWire capture & audio gain pipeline
│   ├── server.py               # Reusable multi-client HTTP server
│   └── web_ui.py               # Embedded dark-mode responsive dashboard template
├── tests/
│   ├── __init__.py
│   └── test_streamer.py        # Automated unit tests for command generators & sync
├── docs/
│   └── hardware_specs.md       # Firefly CAM-3576Q38 pinouts & electrical interfaces
├── requirements.txt
└── .gitignore
```

---

## Hardware Prerequisites

* **Mainboard:** [Firefly CAM-3576Q38](https://www.firefly.store/products/cam-3576q38-38mm-mini-single-board-computer?variant=42706334253140) (or any Rockchip RK3576 / RK3588 embedded SBC).
* **Primary Camera:** MIPI-CSI camera module connected to J4 40-pin connector.
* **Secondary Camera:** USB UVC camera (e.g. Arducam) connected via J5 expansion wafer.
* **Audio:** On-board analog mic header (MIC1) + USB microphone.
* **OS:** Linux with V4L2 kernel modules, FFmpeg, and PipeWire / ALSA.

---

## Quick Start

### 1. Install System Dependencies (on the Board)
```bash
sudo apt-get update && sudo apt-get install -y ffmpeg v4l-utils alsa-utils pipewire
```

### 2. Run the Streaming Engine
```bash
# Default dual-camera stream (1280x720 @ 30 FPS on port 8080)
python3 app.py

# Custom resolutions, orientation, and ports
python3 app.py \
  --mipi-device /dev/video11 --mipi-width 1920 --mipi-height 1080 \
  --usb-device /dev/video25 --usb-width 1280 --usb-height 720 \
  --mipi-rotate 180 --fps 30 --port 8080
```

### 3. Access Live Web Console
Open any web browser on your local network:
```text
http://<BOARD_IP>:8080/
```

### 4. Run Automated Test Suite
Run the unit tests from the repository root (validates command construction and buffer synchronization without needing physical cameras):

```bash
python -m unittest discover tests
```

---

## API Endpoints

| Endpoint | Content-Type | Description |
| :--- | :--- | :--- |
| **`/`** | `text/html` | Responsive surveillance dashboard with multi-camera layout controls |
| **`/stream/mipi`** | `multipart/x-mixed-replace` | Hardware MIPI-CSI live MJPEG video stream |
| **`/stream/usb`** | `multipart/x-mixed-replace` | Secondary USB UVC camera live MJPEG video stream |
| **`/audio/mipi`** | `audio/aac` | On-board ES8311 analog microphone AAC audio stream |
| **`/audio/usb`** | `audio/aac` | USB UVC microphone AAC audio stream |

---

## Development Notes & Attribution

* **Architecture & Embedded Hardware Deployment:** Designed, configured, and tested on the Firefly CAM-3576Q38 mini AI mainboard for fleet surveillance and industrial telematics.
* **AI-Assisted Scaffolding:** Developed with AI pair-programming assistance for modular architecture breakdown, buffer synchronization abstractions, and automated unit test generation.
* **Hardware Validation:** Verified against physical MIPI-CSI (NV12) and USB UVC camera pipelines with PipeWire sound routing on Linux.

---

## License
MIT License.
