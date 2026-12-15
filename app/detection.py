from __future__ import annotations

import hashlib
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

import cv2


VEHICLE_CLASSES = {2, 3, 5, 7}  # COCO: car, motorcycle, bus, truck


def signed_side(point: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])


class TrafficDetector:
    """One-feed worker. YOLO detections are associated over time by ByteTrack.

    A vehicle is counted once when its tracked centroid crosses the configured
    virtual line. The detector stores event hashes and timestamps, not raw video.
    """

    def __init__(self, model_name: str, confidence: float = 0.35, width: int = 960, device: str | None = None):
        self.model_name = model_name
        self.confidence = confidence
        self.width = width
        self.device = device or None
        self.thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.lock = threading.RLock()
        self.latest_jpeg: bytes | None = None
        self.count = 0
        self.events: list[dict[str, Any]] = []
        self.last_frame_at: float | None = None
        self.last_error = ""
        self.status = "idle"
        self._on_count: Callable[[dict[str, Any]], None] | None = None
        self._line = {"x1": 0.1, "y1": 0.62, "x2": 0.9, "y2": 0.62}
        self._last_side: dict[int, float] = {}
        self._counted: set[int] = set()

    def start(self, url: str, url_type: str, line: dict[str, float], on_count: Callable[[dict[str, Any]], None]) -> None:
        self.stop()
        self.stop_event = threading.Event()
        self._line = line
        self._on_count = on_count
        with self.lock:
            self.count = 0
            self.events = []
            self.last_error = ""
            self.status = "connecting"
            self.latest_jpeg = None
            self.last_frame_at = None
            self._last_side = {}
            self._counted = set()
        self.thread = threading.Thread(target=self._run, args=(url, url_type), daemon=True, name="traffic-detector")
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        thread = self.thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)
        self.thread = None

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "status": self.status,
                "count": self.count,
                "lastFrameAt": self.last_frame_at,
                "lastError": self.last_error,
                "events": list(self.events[-250:]),
            }

    def jpeg(self) -> bytes | None:
        with self.lock:
            return self.latest_jpeg

    def mjpeg(self):
        # Keep the browser's MJPEG connection alive across betting rounds.
        # Detector workers stop between rounds, but the preview URL remains mounted.
        while True:
            frame = self.jpeg()
            if frame:
                yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n"
            time.sleep(0.08)

    def _emit_crossing(self, track_id: int, direction: str) -> None:
        at = datetime.now(timezone.utc).isoformat()
        digest = hashlib.sha256(f"{track_id}:{at}:{direction}".encode()).hexdigest()
        event = {"id": str(uuid.uuid4()), "trackId": track_id, "at": at, "direction": direction, "evidenceHash": digest}
        with self.lock:
            if track_id in self._counted:
                return
            self._counted.add(track_id)
            self.count += 1
            self.events.append(event)
        if self._on_count:
            self._on_count(event)

    def _run(self, url: str, url_type: str) -> None:
        if url.startswith("simulation://"):
            self._simulate()
            return
        try:
            from ultralytics import YOLO
            model = YOLO(self.model_name)
            capture_url = url
            # OpenCV/FFmpeg can read HLS, MJPEG, MP4 and many RTSP sources.
            cap = cv2.VideoCapture(capture_url, cv2.CAP_FFMPEG)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if not cap.isOpened():
                raise RuntimeError("could not open camera stream")
            with self.lock:
                self.status = "live"
            failures = 0
            while not self.stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    failures += 1
                    if failures >= 30:
                        raise RuntimeError("camera stream stopped returning frames")
                    time.sleep(0.15)
                    continue
                failures = 0
                height, width = frame.shape[:2]
                if width > self.width:
                    scale = self.width / width
                    frame = cv2.resize(frame, (self.width, int(height * scale)))
                h, w = frame.shape[:2]
                result = model.track(
                    frame, persist=True, tracker="bytetrack.yaml", conf=self.confidence,
                    classes=sorted(VEHICLE_CLASSES), verbose=False, device=self.device,
                )[0]
                self._process_result(result, w, h)
                self._draw(frame)
                encoded, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
                if encoded:
                    with self.lock:
                        self.latest_jpeg = buffer.tobytes()
                        self.last_frame_at = time.time()
            cap.release()
            with self.lock:
                if self.status != "error":
                    self.status = "stopped"
        except Exception as exc:
            with self.lock:
                self.status = "error"
                self.last_error = str(exc)[:500]

    def _process_result(self, result: Any, width: int, height: int) -> None:
        boxes = getattr(result, "boxes", None)
        if boxes is None or boxes.id is None:
            return
        coords = boxes.xyxy.cpu().numpy()
        ids = boxes.id.int().cpu().tolist()
        line = self._pixel_line(width, height)
        a, b = line
        for box, track_id in zip(coords, ids):
            x1, y1, x2, y2 = [float(x) for x in box]
            center = ((x1 + x2) / 2, (y1 + y2) / 2)
            side = signed_side(center, a, b)
            prior = self._last_side.get(int(track_id))
            if prior is not None and prior * side < 0:
                self._emit_crossing(int(track_id), "forward" if prior < 0 else "reverse")
            self._last_side[int(track_id)] = side

    def _pixel_line(self, width: int, height: int):
        return (
            (self._line["x1"] * width, self._line["y1"] * height),
            (self._line["x2"] * width, self._line["y2"] * height),
        )

    def _draw(self, frame) -> None:
        h, w = frame.shape[:2]
        (x1, y1), (x2, y2) = self._pixel_line(w, h)
        cv2.line(frame, (int(x1), int(y1)), (int(x2), int(y2)), (40, 220, 255), 3)
        cv2.putText(frame, f"CROSSED: {self.count}", (18, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255,255,255), 2)

    def _simulate(self) -> None:
        import random
        with self.lock:
            self.status = "live"
            self.last_frame_at = time.time()
        while not self.stop_event.wait(random.uniform(1.0, 3.2)):
            track_id = random.randint(10000, 99999999)
            self._emit_crossing(track_id, random.choice(["forward", "reverse"]))
            # A generated image keeps the same preview endpoint usable in demo.
            canvas = __import__("numpy").zeros((480, 854, 3), dtype="uint8")
            canvas[:] = (20, 28, 38)
            cv2.line(canvas, (85, 300), (770, 300), (40, 220, 255), 3)
            cv2.putText(canvas, "TRAFFIC SIMULATION", (34, 60), cv2.FONT_HERSHEY_SIMPLEX, 1, (220,230,240), 2)
            cv2.putText(canvas, f"VEHICLES CROSSED: {self.count}", (34, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255,255,255), 2)
            ok, buf = cv2.imencode(".jpg", canvas)
            if ok:
                with self.lock:
                    self.latest_jpeg = buf.tobytes()
                    self.last_frame_at = time.time()
