"""
Unit tests for Rockchip RK3576 Dual-Camera & Audio Streaming Engine.
"""

import threading
import time
import unittest

from streamer.audio import build_ffmpeg_audio_cmd
from streamer.video import FrameStore, build_ffmpeg_video_cmd
from streamer.web_ui import generate_dashboard_html


class TestStreamerCommandBuilders(unittest.TestCase):
    def test_mipi_ffmpeg_command_180_rotation(self):
        cmd = build_ffmpeg_video_cmd("mipi", "/dev/video11", 1280, 720, 30, rotate_angle=180)
        self.assertIn("-f", cmd)
        self.assertIn("v4l2", cmd)
        self.assertIn("nv12", cmd)
        self.assertIn("/dev/video11", cmd)
        self.assertIn("fps=30,hflip,vflip", ",".join(cmd))
        self.assertIn("image2pipe", cmd)

    def test_mipi_ffmpeg_command_90_rotation(self):
        cmd = build_ffmpeg_video_cmd("mipi", "/dev/video11", 1920, 1080, 25, rotate_angle=90)
        self.assertIn("fps=25,transpose=1", ",".join(cmd))

    def test_usb_ffmpeg_command_passthrough(self):
        cmd = build_ffmpeg_video_cmd("usb", "/dev/video25", 1280, 720, 30)
        self.assertIn("v4l2", cmd)
        self.assertIn("-input_format", cmd)
        self.assertIn("mjpeg", cmd)
        self.assertIn("copy", cmd)  # Zero-copy MJPEG pass-through
        self.assertIn("/dev/video25", cmd)

    def test_audio_ffmpeg_command_parameters(self):
        cmd = build_ffmpeg_audio_cmd("hw:0,0", rate=16000, channels=2, gain=1.5)
        self.assertIn("-f", cmd)
        self.assertIn("alsa", cmd)
        self.assertIn("16000", cmd)
        self.assertIn("volume=1.5,asetpts=PTS-STARTPTS", ",".join(cmd))
        self.assertIn("aac", cmd)
        self.assertIn("adts", cmd)


class TestFrameStoreSynchronization(unittest.TestCase):
    def test_publish_and_retrieve(self):
        store = FrameStore()
        fake_jpeg = b"\xff\xd8\xff\xe0test\xff\xd9"
        store.publish(fake_jpeg, 1280, 720, 30.0)

        jpg, seq = store.wait_next(0, timeout=1.0)
        self.assertEqual(jpg, fake_jpeg)
        self.assertEqual(seq, 1)
        self.assertEqual(store.width, 1280)
        self.assertEqual(store.height, 720)
        self.assertEqual(store.fps, 30.0)

    def test_multithreaded_wait_next_notification(self):
        store = FrameStore()
        result = {}

        def consumer():
            jpg, seq = store.wait_next(0, timeout=2.0)
            result["seq"] = seq
            result["jpg"] = jpg

        t = threading.Thread(target=consumer)
        t.start()

        time.sleep(0.05)
        fake_frame = b"\xff\xd8frame\xff\xd9"
        store.publish(fake_frame, 640, 480, 25.0)

        t.join(timeout=1.0)
        self.assertEqual(result.get("seq"), 1)
        self.assertEqual(result.get("jpg"), fake_frame)


class TestWebUIDashboard(unittest.TestCase):
    def test_html_dashboard_generation(self):
        store_mipi = FrameStore()
        store_mipi.width, store_mipi.height, store_mipi.fps = 1280, 720, 30.0
        stores = {"mipi": store_mipi}
        audio_cfg = {"mipi": {"label": "Board ES8311 Mic"}}

        html = generate_dashboard_html(stores, audio_cfg).decode("utf-8")
        self.assertIn("/stream/mipi", html)
        self.assertIn("/audio/mipi", html)
        self.assertIn("Board ES8311 Mic", html)
        self.assertIn("Side-by-Side", html)
        self.assertIn("Top &amp; Bottom", html)


if __name__ == "__main__":
    unittest.main()
