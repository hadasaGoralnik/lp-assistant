"""Camera configuration.

Secrets (host, user, password) come only from environment variables / the git-ignored .env.
config/cameras.yaml holds the non-secret camera list: id, name, AxxonOne device number, role.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import yaml
from dotenv import load_dotenv

from lp.core.redact import register_secret

ROLES = {"entrance", "exit", "checkout", "shelf", "high_value", "overview", "staff", "outdoor", "other"}
STREAMS = {"main": "0:0", "sub": "0:1"}  # AxxonOne: video:0:0 = main (high-res), video:0:1 = sub (low-res)


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class CameraConfig:
    id: str
    name: str
    role: str
    url: str = field(repr=False)  # contains credentials: never log, never return from the API
    is_file: bool = False
    enabled: bool = True
    rtsp_transport: str = "tcp"  # "tcp" = plain RTSP; "http" = RTSP tunnelled over the AxxonOne web port


def load_env(env_file: str | os.PathLike | None = None) -> None:
    load_dotenv(env_file or Path.cwd() / ".env", override=False)
    for key in ("AXXON_PASSWORD", "AXXON_USER"):
        register_secret(os.environ.get(key))


def _require_env(key: str) -> str:
    val = os.environ.get(key, "").strip()
    if not val:
        raise ConfigError(f"Missing {key} in environment / .env")
    return val


def axxon_mode() -> str:
    """AXXON_RTSP_MODE: "direct" (RTSP port, usually 554) or "http" (RTSP over the web port, via /rtspproxy).

    Use "http" when only the AxxonOne web port is reachable (e.g. the router forwards just that port).
    """
    mode = os.environ.get("AXXON_RTSP_MODE", "direct").strip().lower() or "direct"
    if mode not in ("direct", "http"):
        raise ConfigError(f"AXXON_RTSP_MODE must be 'direct' or 'http', got {mode!r}")
    return mode


def axxon_rtsp_url(device: int, stream: str = "sub") -> str:
    if stream not in STREAMS:
        raise ConfigError(f"stream must be one of {sorted(STREAMS)}, got {stream!r}")
    host = _require_env("AXXON_HOST")
    if axxon_mode() == "http":
        port = os.environ.get("AXXON_WEB_PORT", "80").strip() or "80"
        prefix = "rtspproxy/"
    else:
        port = os.environ.get("AXXON_RTSP_PORT", "554").strip() or "554"
        prefix = ""
    server = _require_env("AXXON_SERVER_NAME")
    user = quote(_require_env("AXXON_USER"), safe="")
    pw = quote(_require_env("AXXON_PASSWORD"), safe="")
    register_secret(pw)
    path = f"{prefix}hosts/{quote(server, safe='')}/DeviceIpint.{int(device)}/SourceEndpoint.video:{STREAMS[stream]}"
    return f"rtsp://{user}:{pw}@{host}:{port}/{path}"


def _camera_from_entry(entry: dict, defaults: dict, base_dir: Path) -> CameraConfig:
    raw_id = entry.get("id")
    if not isinstance(raw_id, (str, int)) or isinstance(raw_id, bool) or not str(raw_id).strip():
        raise ConfigError(f"camera id must be text (put it in quotes, e.g. \"off\"): {entry!r}")
    cam_id = str(raw_id).strip()
    role = entry.get("role", "other")
    if role not in ROLES:
        raise ConfigError(f"{cam_id}: unknown role {role!r} (allowed: {sorted(ROLES)})")
    name = str(entry.get("name", cam_id))
    enabled = bool(entry.get("enabled", True))
    stream = entry.get("stream", defaults.get("stream", "sub"))

    sources = [k for k in ("device", "url_env", "file") if k in entry]
    if len(sources) != 1:
        raise ConfigError(f"{cam_id}: set exactly one of device / url_env / file (got {sources})")

    if "file" in entry:
        path = Path(entry["file"])
        if not path.is_absolute():
            path = (base_dir / path).resolve()
        return CameraConfig(cam_id, name, role, str(path), is_file=True, enabled=enabled)
    if "url_env" in entry:
        url = _require_env(entry["url_env"])
        return CameraConfig(cam_id, name, role, url, enabled=enabled)
    transport = "http" if axxon_mode() == "http" else "tcp"
    return CameraConfig(
        cam_id, name, role, axxon_rtsp_url(entry["device"], stream), enabled=enabled, rtsp_transport=transport
    )


def load_cameras(
    path: str | os.PathLike, *, only_enabled: bool = True, only_ids: set[str] | None = None
) -> list[CameraConfig]:
    """Load the camera list. only_ids: build just these cameras (others may lack .env settings)."""
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"{path} not found (copy config/cameras.example.yaml)")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    defaults = data.get("defaults", {}) or {}
    # relative file paths are resolved against the project root (parent of config/)
    base_dir = path.resolve().parent.parent
    entries = data.get("cameras", []) or []
    if only_ids is not None:
        known = {str(e.get("id")) for e in entries}
        unknown = only_ids - known
        if unknown:
            raise ConfigError(f"unknown camera ids: {sorted(unknown)}")
        entries = [e for e in entries if str(e.get("id")) in only_ids]
    cams = [_camera_from_entry(e, defaults, base_dir) for e in entries]
    ids = [c.id for c in cams]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ConfigError(f"duplicate camera ids: {sorted(dupes)}")
    return [c for c in cams if c.enabled or not only_enabled]
