import time

from fastapi.testclient import TestClient

from lp.core.config import CameraConfig
from lp.ingest.stream import StreamWorker
from lp.viewer.app import create_app


def wait_for(pred, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_file_worker_produces_frames(sample_video):
    w = StreamWorker(CameraConfig("t", "test", "other", str(sample_video), is_file=True))
    w.start()
    try:
        assert wait_for(lambda: w.get_status()["frames"] >= 3)
        s = w.get_status()
        assert s["state"] == "live" and (s["width"], s["height"]) == (320, 240)
        assert abs(s["last_frame_at"] - time.time()) < 5  # our own clock
        jpg = w.latest_jpeg(160)
        assert jpg[:2] == b"\xff\xd8"
    finally:
        w.stop(); w.join(5)


def test_bad_source_reports_error_and_hides_credentials():
    w = StreamWorker(CameraConfig("bad", "bad", "other", "rtsp://user:topsecret@127.0.0.1:9/x"))
    w.start()
    try:
        assert wait_for(lambda: w.get_status()["state"] == "error", 15)
        err = w.get_status()["last_error"]
        assert err and "topsecret" not in err and "user:" not in err
    finally:
        w.stop(); w.join(5)


def test_api(sample_video):
    cam = CameraConfig("t", "test", "other", str(sample_video), is_file=True)
    with TestClient(create_app([cam])) as client:
        assert "Camera check" in client.get("/").text
        assert wait_for(lambda: client.get("/api/cameras").json()[0]["frames"] > 0)
        status = client.get("/api/cameras").json()
        assert "url" not in status[0] and str(sample_video) not in str(status)
        r = client.get("/api/cameras/t/snapshot.jpg?w=200")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert client.get("/api/cameras/nope/snapshot.jpg").status_code == 404
