"""
Comprehensive unit test suite for Firefly CAM-3576Q38 Dual-Camera & Audio Streamer.
Validates parser chunk boundaries, buffer synchronization, multi-subscriber broadcasting,
process management, and HTTP endpoint status codes without requiring physical hardware.
"""

import http.client
import os
import subprocess
import sys
import threading
import time
import unittest
import urllib.request
import urllib.error

from streamer.audio import AudioBroadcaster, build_ffmpeg_audio_cmd
from streamer.server import (
    ReusableThreadingHTTPServer,
    StreamHandler,
)
from streamer.video import (
    FrameStore,
    build_ffmpeg_video_cmd,
    extract_jpeg_frames,
    terminate_proc,
)
from streamer.web_ui import generate_dashboard_html


class TestStreamerCommandBuilders(unittest.TestCase):
    def test_mipi_ffmpeg_command_180_rotation(self):
        cmd = build_ffmpeg_video_cmd("mipi", "/dev/video11", 1280, 720, 30, rotate_angle=180)
        self.assertIn("-nostdin", cmd)
        self.assertIn("v4l2", cmd)
        self.assertIn("nv12", cmd)
        self.assertIn("/dev/video11", cmd)
        self.assertIn("fps=30,hflip,vflip", ",".join(cmd))
        self.assertIn("mjpeg", cmd)

    def test_usb_ffmpeg_command_passthrough(self):
        cmd = build_ffmpeg_video_cmd("usb", "/dev/video25", 1280, 720, 30)
        self.assertIn("v4l2", cmd)
        self.assertIn("-input_format", cmd)
        self.assertIn("mjpeg", cmd)
        self.assertIn("copy", cmd)  # Pass-through copy without re-encoding
        self.assertIn("/dev/video25", cmd)

    def test_audio_ffmpeg_command_parameters(self):
        cmd = build_ffmpeg_audio_cmd("hw:CARD=rockchipes8311,DEV=0", rate=16000, channels=2, gain=1.5)
        self.assertIn("-nostdin", cmd)
        self.assertIn("alsa", cmd)
        self.assertIn("16000", cmd)
        self.assertIn("volume=1.5,asetpts=PTS-STARTPTS", ",".join(cmd))
        self.assertIn("aac", cmd)
        self.assertIn("adts", cmd)


class TestJpegChunkParsing(unittest.TestCase):
    def test_extract_jpeg_complete_frame(self):
        buf = bytearray(b"\xff\xd8\xff\xe0payload123\xff\xd9")
        frames = extract_jpeg_frames(buf)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0], b"\xff\xd8\xff\xe0payload123\xff\xd9")
        self.assertEqual(len(buf), 0)

    def test_extract_jpeg_split_across_boundary_chunks(self):
        buf = bytearray()
        # Feed fragmented slices where markers span chunk boundaries
        chunk1 = b"garbage\xff"
        chunk2 = b"\xd8\xff\xe0fra"
        chunk3 = b"me_data\xff"
        chunk4 = b"\xd9"

        buf.extend(chunk1)
        self.assertEqual(extract_jpeg_frames(buf), [])

        buf.extend(chunk2)
        self.assertEqual(extract_jpeg_frames(buf), [])

        buf.extend(chunk3)
        self.assertEqual(extract_jpeg_frames(buf), [])

        buf.extend(chunk4)
        frames = extract_jpeg_frames(buf)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0], b"\xff\xd8\xff\xe0frame_data\xff\xd9")
        self.assertEqual(len(buf), 0)

        # Verify trailing 0xFF byte is preserved for the next chunk's SOI
        buf.extend(b"\xff")
        self.assertEqual(extract_jpeg_frames(buf), [])
        self.assertEqual(bytes(buf), b"\xff")

    def test_extract_multiple_frames_in_single_buffer(self):
        buf = bytearray(b"\xff\xd8f1\xff\xd9junk\xff\xd8f2\xff\xd9")
        frames = extract_jpeg_frames(buf)
        self.assertEqual(len(frames), 2)
        self.assertEqual(frames[0], b"\xff\xd8f1\xff\xd9")
        self.assertEqual(frames[1], b"\xff\xd8f2\xff\xd9")


class TestFrameStoreSynchronization(unittest.TestCase):
    def test_publish_and_retrieve(self):
        store = FrameStore()
        fake_jpeg = b"\xff\xd8\xff\xe0test\xff\xd9"
        store.publish(fake_jpeg, 1280, 720, 30.0)

        jpg, seq, is_online = store.wait_next(0, timeout=1.0)
        self.assertEqual(jpg, fake_jpeg)
        self.assertEqual(seq, 1)
        self.assertTrue(is_online)
        self.assertEqual(store.width, 1280)
        self.assertEqual(store.height, 720)
        self.assertEqual(store.fps, 30.0)

    def test_multithreaded_concurrent_client_reads(self):
        store = FrameStore()
        client_count = 4
        results = [None] * client_count

        def reader(idx):
            jpg, seq, _ = store.wait_next(0, timeout=2.0)
            results[idx] = (seq, jpg)

        threads = [threading.Thread(target=reader, args=(i,)) for i in range(client_count)]
        for t in threads:
            t.start()

        time.sleep(0.05)
        fake_frame = b"\xff\xd8broadcast_frame\xff\xd9"
        store.publish(fake_frame, 1920, 1080, 30.0)

        for t in threads:
            t.join(timeout=1.0)

        for i in range(client_count):
            self.assertEqual(results[i], (1, fake_frame))

    def test_store_offline_notification(self):
        store = FrameStore()
        store.publish(b"\xff\xd8first\xff\xd9", 1280, 720, 30.0)
        self.assertTrue(store.is_online)

        store.set_offline()
        self.assertFalse(store.is_online)
        self.assertEqual(store.fps, 0.0)


class TestAudioBroadcaster(unittest.TestCase):
    def test_multi_subscriber_broadcasting(self):
        broadcaster = AudioBroadcaster(max_queue_size=10)
        q1 = broadcaster.subscribe()
        q2 = broadcaster.subscribe()

        chunk = b"\xff\xf1audio_data_chunk"
        broadcaster.broadcast(chunk)

        self.assertEqual(q1.get(timeout=0.5), chunk)
        self.assertEqual(q2.get(timeout=0.5), chunk)

        broadcaster.unsubscribe(q1)
        broadcaster.unsubscribe(q2)

    def test_queue_overflow_drops_oldest(self):
        broadcaster = AudioBroadcaster(max_queue_size=2)
        q = broadcaster.subscribe()

        broadcaster.broadcast(b"chunk1")
        broadcaster.broadcast(b"chunk2")
        broadcaster.broadcast(b"chunk3")  # Exceeds max_queue_size 2

        item1 = q.get(timeout=0.5)
        item2 = q.get(timeout=0.5)
        self.assertEqual(item1, b"chunk2")
        self.assertEqual(item2, b"chunk3")
        broadcaster.unsubscribe(q)


class TestProcessTermination(unittest.TestCase):
    def test_terminate_running_process(self):
        # Explicitly launch in an isolated session on POSIX to prevent affecting test runner
        kwargs = {}
        if hasattr(os, "setsid"):
            kwargs["start_new_session"] = True
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"], **kwargs)
        self.assertIsNone(proc.poll())
        terminate_proc(proc)
        self.assertIsNotNone(proc.poll())

    def test_terminate_none_process(self):
        # Should not raise exception
        terminate_proc(None)


class TestHTTPServerEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store_mipi = FrameStore()
        cls.store_mipi.publish(b"\xff\xd8frame\xff\xd9", 1280, 720, 30.0)
        cls.audio_broadcaster = AudioBroadcaster()

        StreamHandler.stores = {"mipi": cls.store_mipi}
        StreamHandler.broadcasters = {"mipi": cls.audio_broadcaster}
        StreamHandler.audio_cfg = {"mipi": {"label": "Board ES8311 Mic", "device": "default"}}
        StreamHandler.auth_token = "secret123"
        StreamHandler.stop_event = threading.Event()

        cls.server = ReusableThreadingHTTPServer(("127.0.0.1", 0), StreamHandler)
        cls.port = cls.server.server_address[1]
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        StreamHandler.stop_event.set()
        cls.server.shutdown()
        cls.server.server_close()

    def test_dashboard_with_auth_token(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/?token=secret123")
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
            self.assertIn("Firefly CAM-3576Q38 Dual-Camera", body)
            self.assertIn("/stream/mipi", body)

    def test_unauthorized_when_token_missing(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/")
        try:
            urllib.request.urlopen(req)
            self.fail("Expected 401 Unauthorized")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 401)

    def test_not_found_endpoint(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/invalid_route?token=secret123")
        try:
            urllib.request.urlopen(req)
            self.fail("Expected 404 Not Found")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)

    def test_not_found_stream_source(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/stream/nonexistent?token=secret123")
        try:
            urllib.request.urlopen(req)
            self.fail("Expected 404 Not Found")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)


if __name__ == "__main__":
    unittest.main()
