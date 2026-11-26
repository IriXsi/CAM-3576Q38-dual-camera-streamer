# Hardware Architecture & Interface Specification

## 1. Primary References & Datasources

* **Product Page:** [Firefly CAM-3576Q38 38mm Mini Single Board Computer](https://www.firefly.store/products/cam-3576q38-38mm-mini-single-board-computer?variant=42706334253140)
* **Hardware Specification Document:** *CAM-3576Q38 / CAM-3576JQ38 / CAM-3576MQ38 Specification (English Version 1.0)*, published by T-Chip Intelligent Technology Co., Ltd.
* **Empirical Board Setup:** Physical tests and device node mappings observed on author's CAM-3576Q38 board running Debian Linux.

---

## 2. Separation of Board Capabilities vs. Project Usage

To maintain clear academic and technical precision, the table below separates the complete SoC hardware specifications from what this software demo currently utilizes:

| Subsystem / Feature | RK3576 Board Specification (per vendor) | What This Project Actively Uses |
| :--- | :--- | :--- |
| **CPU** | Octa-core 64-bit ($4\times\text{Cortex-A72} @ 2.2\,\text{GHz} + 4\times\text{Cortex-A53} @ 1.8\,\text{GHz}$) | Runs Python streaming runtime, threading synchronization, and FFmpeg subprocesses. |
| **NPU** | 6 TOPS NPU (dual-core, INT4/INT8/FP16/BF16) | **Unused.** (Reserved for future downstream on-device edge AI inference). |
| **GPU** | ARM Mali G52 MC3 @ 1.0 GHz | **Unused.** (Display output handled headless over HTTP). |
| **Hardware VPU** | 4K@60fps H.264/H.265 encoder & 8K decoder | **Unused.** Video streaming uses CPU software MJPEG encoding (`-c:v mjpeg`) for MIPI and pass-through copy (`-c:v copy`) for USB because the web console consumes multipart MJPEG. |
| **ISP** | 16 MP hardware ISP (HDR / AI-ISP per vendor) | Video frame capture via Linux V4L2 ISP driver (`/dev/video11`), outputting NV12 buffers. |
| **Audio Subsystem**| Onboard Everest ES8311 I2S audio codec + USB UVC audio | Captures audio via ALSA / PipeWire and encodes to AAC ADTS stream using software FFmpeg. |

---

## 3. Physical Interfaces & Connectors (per Vendor Datasheet)

According to the official T-Chip CAM-3576Q38 hardware specification:

```text
                                  TOP EDGE
                     [MIC1]         [J6 DEBUG]       [J9 SPK]
                  (2P 1.25mm)      (3P 1.25mm)     (4P 1.25mm)
               ┌──────────────────────────────────────────────────┐
               │                                                  │
   [J7 RJ45/   │                 [ 40-PIN J4 ]                    │
    RS485/12V] │               MIPI-CSI 1x4-LANE                  │
               │                                                  │
               │                 Rockchip RK3576                  │
               │                 AIoT Octa-Core                   │
               │                                                  │
   [J13 REC]   │               [ 24-PIN J5 FPC ]                  │
               │            USB 2.0 / I2C / UART / GPIO           │
               │                                                  │
               └──────────────────────────────────────────────────┘
                 [TF Card]      [Type-C]       [WiFi6 Antenna]
                                 BOTTOM EDGE
```

### Connector Details (per Vendor Datasheet)
* **J4 (40-Pin 0.5mm Pitch):** Dedicated 4-lane MIPI-CSI camera interface supporting up to 4K sensor input.
* **J5 (24-Pin 0.5mm Pitch FPC):** Expansion wafer carrying USB 2.0 Host signals (`USB2_HOST1_DP`, `USB2_HOST1_DM`), I2C, UART, and GPIO.
* **MIC1 (2-Pin 1.25mm Pitch):** Analog microphone input routed directly to the onboard Everest ES8311 codec.
* **J9 (4-Pin 1.25mm Pitch):** Speaker power amplifier output (1.3W @ 8Ω).

---

## 4. Empirical Linux Device Mappings (Observed on Author's Board)

The following devices and driver nodes were observed on the author's physical test bench:

* **Primary MIPI Camera:**
  * **Device Node:** `/dev/video11` (Rockchip ISP driver `/dev/v4l-subdev*` pipe).
  * **Input Format:** Raw NV12 buffer (`-pix_fmt nv12`).
  * **Orientation:** Handled via software FFmpeg filter (`hflip,vflip` for 180° rotation).

* **Secondary USB Camera (Arducam UVC):**
  * **Device Node:** `/dev/video25` (Standard Linux `uvcvideo` kernel driver).
  * **Input Format:** Hardware MJPEG stream (`-input_format mjpeg`).
  * **Processing:** Pass-through stream copy via FFmpeg (`-c:v copy`), avoiding re-encoding CPU overhead.

* **Audio Routing (Observed via PipeWire / ALSA):**
  * **Onboard Mic:** Everest ES8311 codec (typically exposed as ALSA `hw:CARD=rockchipes8311,DEV=0` or PipeWire source).
  * **USB Mic:** Arducam UVC integrated microphone (exposed as standard USB Audio Class device).
  * *Note:* PipeWire numeric node IDs (e.g. 81, 83) are assigned dynamically at boot and may change; configuring named ALSA device strings is recommended for reproducibility.
