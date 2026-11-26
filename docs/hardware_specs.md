# Hardware Architecture & Interface Specification

## Target Mainboard: Firefly CAM-3576Q38

The **CAM-3576Q38** is an ultra-compact ($38\times38\times11.5\,\text{mm}$, $\approx 21\,\text{g}$) high-performance AIoT single-board computer built around the **Rockchip RK3576** octa-core processor.

### Core Processing Units
* **SoC:** Rockchip RK3576 (Octa-core 64-bit: $4\times\text{Cortex-A72} @ 2.2\,\text{GHz} + 4\times\text{Cortex-A53}$).
* **NPU:** 6 TOPS NPU supporting INT4/INT8/INT16/FP16/BF16/TF32 dual-core acceleration.
* **GPU:** ARM Mali G52 MC3 @ 1GHz with 2D hardware blitter.
* **Image Signal Processor (ISP):** 16 MP hardware ISP with low-light noise reduction, RGB-IR support, up to 120 dB HDR, and AI-ISP enhancement.
* **Hardware Codecs:**
  * Decoding: 8K@30fps / 4K@120fps (H.265/HEVC, VP9, AV1).
  * Encoding: 4K@60fps (H.265/HEVC, H.264/AVC).
  * Image Codec: 4K@60fps hardware MJPEG.

---

## Connector & Pinout Mapping

```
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

### 1. (J4) MIPI-CSI 40-Pin 0.5mm Interface
Connected to the primary high-resolution MIPI camera module (e.g., OV5640 / IMX415):
* **Format:** MIPI D-PHY CSI-1 / CSI-2 ($1\times4$-lanes, up to 4K resolution).
* **Linux Device Node:** `/dev/video11` (V4L2 capture via Rockchip ISP).
* **Pixel Format:** NV12 raw video buffer.

### 2. (J5) 24-Pin 0.5mm FPC Expansion Interface
Carries power and high-speed USB 2.0 host signals:
* **Pin 5/6:** `USB2_HOST1_DP` / `USB2_HOST1_DM`.
* **Connected Device:** Secondary USB UVC camera (Arducam wide-angle camera with built-in microphone).
* **Linux Device Node:** `/dev/video25` (MJPEG hardware stream).

### 3. Audio Codecs & Routing
* **Channel 1 (Board ES8311 Codec):** Connected to J9/MIC1 on-board analog header via I2S, managed through ALSA/PipeWire default source (`wpctl id: 83`).
* **Channel 2 (USB Microphone):** Connected via the UVC audio interface over USB 2.0, managed through PipeWire source (`wpctl id: 81`).
