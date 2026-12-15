# lp-assistant

Loss-prevention **review assistant** for a small grocery store. It follows people on camera, builds
timelines, and flags a small number of clips for a **human** to review. It never decides that
someone is a thief and never accuses anyone.

Status: **step 1, camera viewer.** It connects to the AxxonOne cameras and shows them on a local page.
Detection, tracking, zones, sessions and the review page come next (see the plan below).

## Setup

```bash
cd ~/lp-assistant
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

### Secrets (`.env`, git-ignored)

Fill in `.env` (template: `.env.example`). Use an AxxonOne account that can **only view**.
Special characters in the password are fine (they are URL-encoded automatically).
Keep the file private: `chmod 600 .env`.

| Variable | Meaning |
|---|---|
| `AXXON_HOST` | AxxonOne server address |
| `AXXON_RTSP_PORT` | RTSP port (default 554) |
| `AXXON_WEB_PORT` | Web client port (82 here), used by `lp-discover` |
| `AXXON_SERVER_NAME` | AxxonOne server name used in RTSP paths (`/hosts/<name>/…`) |
| `AXXON_USER`, `AXXON_PASSWORD` | Viewer account |

Credentials are never printed: logs, errors and the web API show `rtsp://***@host/…`.

### Cameras (`config/cameras.yaml`, git-ignored)

The list of cameras (id, AxxonOne number, name, role). Example: `config/cameras.example.yaml`.
`stream: sub` (default) uses the low-resolution stream (cheap); `stream: main` uses full resolution.

## Commands

```bash
.venv/bin/lp-discover            # ask AxxonOne for its camera list + server name (best effort)
.venv/bin/lp-discover --yaml     # same, as a cameras.yaml draft
.venv/bin/lp-check-cameras       # open every camera for 8 s, print a status table
.venv/bin/lp-check-cameras --only cam22,cam06
.venv/bin/lp-viewer              # web page: http://127.0.0.1:8080
.venv/bin/lp-viewer --only cam02,cam04,cam06,cam22,cam25
.venv/bin/pytest -q              # tests
```

The viewer shows a grid of snapshots (1 per second) with each camera's state (live / connecting /
error / stale), resolution, codec, measured fps and time since the last frame. Click a camera for a
live view. It listens on 127.0.0.1 only. Do not expose it to the network.

## Design rules

- Layers: ingest → perception → zones → events → sessions → review, each behind an interface.
- Timestamps come from this machine's clock when a frame arrives (the cameras' burned-in dates are wrong).
- Everything probabilistic carries a confidence. Hidden or unknown time is "uncertain", never suspicious.
- Privacy: no face recognition. Appearance data is deleted when a visit ends. Only clips tied to
  flagged events are kept, with a configurable retention period.

## Plan

1. ✅ Camera viewer (connect, reconnect, status).
2. Tracking preview: one camera or file → people boxes + IDs + CSV (track id, time, position).
3. Zones (entrance / exit / checkout / shelf) + drawing tool.
4. Session timelines + SQLite event store.
5. Rolling buffer + clip export.
6. Review page (theft / not theft / unsure). The labels become training data.

Later, not implemented yet: pick detection, concealment detection, cross-camera re-identification, POS.

## Licenses of dependencies

PyAV (BSD), OpenCV (Apache-2.0), FastAPI/Starlette/Uvicorn (MIT/BSD), PyYAML (MIT), httpx (BSD).
Planned: RF-DETR (Apache-2.0) and ByteTrack via `supervision` (MIT). Ultralytics YOLO and `boxmot`
are AGPL-3.0 and are deliberately not used.
