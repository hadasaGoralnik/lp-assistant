"""Local camera viewer: a grid of all configured cameras with live connection status.

Binds to 127.0.0.1 by default: the page shows store video and must not be exposed to the network.
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import logging
from contextlib import asynccontextmanager
from importlib import resources

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, Response, StreamingResponse

from lp.core.config import CameraConfig, ConfigError, load_cameras, load_env
from lp.core.redact import setup_logging
from lp.ingest.stream import StreamWorker

log = logging.getLogger(__name__)

START_STAGGER_S = 0.3  # seconds between opening consecutive cameras


def create_app(cameras: list[CameraConfig], *, start_workers: bool = True) -> FastAPI:
    workers: dict[str, StreamWorker] = {
        c.id: StreamWorker(c, start_delay=i * START_STAGGER_S) for i, c in enumerate(cameras)
    }

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_workers:
            for w in workers.values():
                w.start()
            log.info("started %d camera readers", len(workers))
        yield
        for w in workers.values():
            w.stop()

    app = FastAPI(title="LP camera viewer", lifespan=lifespan)
    app.state.workers = workers

    def worker(cam_id: str) -> StreamWorker:
        w = workers.get(cam_id)
        if w is None:
            raise HTTPException(404, "unknown camera")
        return w

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return resources.files("lp.viewer").joinpath("static/index.html").read_text(encoding="utf-8")

    @app.get("/api/cameras")
    def cameras_status() -> list[dict]:
        return [w.get_status() for w in workers.values()]  # never includes the URL

    @app.get("/api/cameras/{cam_id}/snapshot.jpg")
    def snapshot(cam_id: str, w: int = Query(640, ge=160, le=3840)) -> Response:
        jpg = worker(cam_id).latest_jpeg(max_width=w)
        if jpg is None:
            raise HTTPException(503, "no frame yet")
        return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/api/cameras/{cam_id}/mjpeg")
    async def mjpeg(
        cam_id: str,
        w: int = Query(1280, ge=160, le=3840),
        fps: float = Query(8.0, gt=0, le=25),
    ) -> StreamingResponse:
        wk = worker(cam_id)
        boundary = "frame"

        async def gen():
            last_seq = -1
            while True:
                st = wk.get_status()
                if st["state"] == "stopped":
                    return
                jpg = await asyncio.to_thread(wk.latest_jpeg, w)
                seq = st["frames"]
                if jpg is not None and seq != last_seq:
                    last_seq = seq
                    yield (
                        f"--{boundary}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpg)}\r\n\r\n".encode()
                        + jpg
                        + b"\r\n"
                    )
                await asyncio.sleep(1.0 / fps)

        return StreamingResponse(
            gen(), media_type=f"multipart/x-mixed-replace; boundary={boundary}", headers={"Cache-Control": "no-store"}
        )

    return app


def main() -> None:
    p = argparse.ArgumentParser(description="Local web page showing all configured cameras.")
    p.add_argument("--config", default="config/cameras.yaml")
    p.add_argument("--env-file", default=None, help="default: ./.env")
    p.add_argument("--only", default="", help="comma-separated camera ids to open (default: all enabled)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    args = p.parse_args()

    setup_logging()
    load_env(args.env_file)
    only = {s.strip() for s in args.only.split(",") if s.strip()} or None
    try:
        cams = load_cameras(args.config, only_ids=only)
    except ConfigError as e:
        p.error(str(e))
    if not cams:
        p.error("no cameras configured")

    try:
        loopback = ipaddress.ip_address(args.host).is_loopback
    except ValueError:
        loopback = args.host == "localhost"
    if not loopback:
        log.warning("Binding to %s: anyone who can reach this machine can watch the store cameras.", args.host)

    import uvicorn

    log.info("viewer on http://%s:%d  (%d cameras)", args.host, args.port, len(cams))
    uvicorn.run(create_app(cams), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
