"""One background reader per camera: RTSP (or a local file), reconnects, latest frame + status.

Timestamps are taken from *our* clock when a frame arrives (cameras' burned-in dates are wrong).
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass

import av
import cv2
import numpy as np

from lp.core.config import CameraConfig
from lp.core.redact import redact

log = logging.getLogger(__name__)

OPEN_TIMEOUT_S = 10.0
READ_TIMEOUT_S = 10.0
BACKOFF_MIN_S = 1.0
BACKOFF_MAX_S = 30.0


@dataclass
class StreamStatus:
    camera_id: str
    name: str
    role: str
    state: str = "starting"  # starting | connecting | live | error | stopped
    width: int | None = None
    height: int | None = None
    codec: str | None = None
    fps: float | None = None  # measured arrival rate
    frames: int = 0
    last_frame_at: float | None = None  # unix seconds, our clock
    connected_since: float | None = None
    reconnects: int = 0
    last_error: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["last_frame_age_s"] = None if self.last_frame_at is None else round(time.time() - self.last_frame_at, 2)
        return d


class StreamWorker(threading.Thread):
    def __init__(self, cam: CameraConfig, *, loop_files: bool = True, start_delay: float = 0.0):
        super().__init__(name=f"stream-{cam.id}", daemon=True)
        self.cam = cam
        self.loop_files = loop_files
        self.start_delay = start_delay  # stagger start-up: some servers refuse many simultaneous opens
        self._stop_evt = threading.Event()
        self._lock = threading.Lock()
        self._frame: av.VideoFrame | None = None
        self._frame_seq = 0
        self._jpeg_cache: dict[int, tuple[int, bytes]] = {}  # width -> (seq, jpeg)
        self._arrivals: deque[float] = deque(maxlen=60)
        self.status = StreamStatus(cam.id, cam.name, cam.role)

    # ---- public API -------------------------------------------------------
    def stop(self) -> None:
        self._stop_evt.set()

    def get_status(self) -> dict:
        with self._lock:
            return self.status.to_dict()

    def latest_frame(self) -> tuple[np.ndarray, float, int] | None:
        """(BGR image, arrival time, sequence number) of the newest frame, or None."""
        with self._lock:
            frame, seq, ts = self._frame, self._frame_seq, self.status.last_frame_at
        if frame is None:
            return None
        return frame.to_ndarray(format="bgr24"), ts, seq

    def latest_jpeg(self, max_width: int = 640, quality: int = 75) -> bytes | None:
        with self._lock:
            frame, seq = self._frame, self._frame_seq
            cached = self._jpeg_cache.get(max_width)
        if frame is None:
            return None
        if cached and cached[0] == seq:
            return cached[1]
        img = frame.to_ndarray(format="bgr24")
        h, w = img.shape[:2]
        if w > max_width:
            img = cv2.resize(img, (max_width, round(h * max_width / w)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            return None
        data = buf.tobytes()
        with self._lock:
            self._jpeg_cache[max_width] = (seq, data)
        return data

    # ---- thread -----------------------------------------------------------
    def run(self) -> None:
        if self.start_delay and self._stop_evt.wait(self.start_delay):
            self._set(state="stopped")
            return
        backoff = BACKOFF_MIN_S
        first = True
        while not self._stop_evt.is_set():
            if not first:
                with self._lock:
                    self.status.reconnects += 1
            first = False
            self._set(state="connecting")
            got_frames = False
            try:
                got_frames = self._read_once()
                if self.cam.is_file and not self.loop_files:
                    break
            except Exception as exc:  # network errors, auth errors, decode errors...
                msg = redact(f"{type(exc).__name__}: {exc}")
                self._set(state="error", last_error=msg)
                log.warning("[%s] stream error: %s", self.cam.id, msg)
            if self._stop_evt.is_set():
                break
            backoff = BACKOFF_MIN_S if got_frames else min(backoff * 2, BACKOFF_MAX_S)
            if self.status.state != "error":
                self._set(state="connecting")
            self._stop_evt.wait(backoff)
        self._set(state="stopped")

    def _read_once(self) -> bool:
        """Open the source and read until it ends/fails or stop is requested. Returns True if frames arrived."""
        options = {} if self.cam.is_file else {"rtsp_transport": self.cam.rtsp_transport}
        got = False
        container = av.open(self.cam.url, options=options, timeout=(OPEN_TIMEOUT_S, READ_TIMEOUT_S))
        try:
            stream = container.streams.video[0]
            stream.codec_context.thread_type = "AUTO"
            self._set(codec=stream.codec_context.name)
            pace_start = None
            for frame in container.decode(stream):
                if self._stop_evt.is_set():
                    break
                if self.cam.is_file:  # play files in real time so the viewer behaves like a live camera
                    t = float(frame.time or 0.0)
                    if pace_start is None:
                        pace_start = time.monotonic() - t
                    delay = pace_start + t - time.monotonic()
                    if delay > 0 and self._stop_evt.wait(delay):
                        break
                now = time.time()
                self._arrivals.append(now)
                fps = None
                if len(self._arrivals) >= 2:
                    span = self._arrivals[-1] - self._arrivals[0]
                    fps = round((len(self._arrivals) - 1) / span, 1) if span > 0 else None
                with self._lock:
                    self._frame = frame
                    self._frame_seq += 1
                    st = self.status
                    if not got:
                        st.connected_since = now
                        st.last_error = None
                    st.state = "live"
                    st.width, st.height = frame.width, frame.height
                    st.frames += 1
                    st.last_frame_at = now
                    st.fps = fps
                got = True
        finally:
            container.close()
        if not self.cam.is_file and not self._stop_evt.is_set():
            self._set(state="error", last_error="stream ended")
        return got

    def _set(self, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(self.status, k, v)
