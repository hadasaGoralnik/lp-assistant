"""Ask the AxxonOne web server for its camera list (names, numbers, RTSP access points).

Uses the credentials from .env. Prints no credentials. Best effort: the API path can differ between
AxxonOne installations; if nothing is found, take the server name and camera numbers from the AxxonOne
client instead.
"""

from __future__ import annotations

import argparse
import os
import sys

import httpx
import yaml

from lp.core.config import ConfigError, _require_env, load_env
from lp.core.redact import redact

CANDIDATE_PATHS = ["/camera/list", "/asip-api/camera/list"]


def fetch_camera_list(base: str, user: str, password: str, timeout: float = 10.0) -> tuple[str, list[dict]]:
    errors = []
    with httpx.Client(auth=(user, password), timeout=timeout, follow_redirects=False) as client:
        for path in CANDIDATE_PATHS:
            try:
                r = client.get(base + path)
            except httpx.HTTPError as exc:
                errors.append(f"{path}: {type(exc).__name__}")
                continue
            if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                cams = r.json().get("cameras")
                if isinstance(cams, list):
                    return path, cams
            errors.append(f"{path}: HTTP {r.status_code}")
    raise RuntimeError("camera list not found (" + "; ".join(errors) + ")")


def summarize(cams: list[dict]) -> list[dict]:
    out = []
    for c in cams:
        aps = [s.get("accessPoint", "") for s in c.get("videoStreams", []) or []]
        out.append({
            "display_id": str(c.get("displayId", "")),
            "name": c.get("displayName", ""),
            "enabled": c.get("isActivated", True),
            "access_points": aps,
        })
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--env-file", default=None)
    p.add_argument("--yaml", action="store_true", help="print a cameras.yaml draft instead of a table")
    args = p.parse_args()
    load_env(args.env_file)
    try:
        host, user, pw = _require_env("AXXON_HOST"), _require_env("AXXON_USER"), _require_env("AXXON_PASSWORD")
    except ConfigError as e:
        sys.exit(str(e))
    base = f"http://{host}:{os.environ.get('AXXON_WEB_PORT', '80')}"
    try:
        path, cams = fetch_camera_list(base, user, pw)
    except Exception as e:
        sys.exit(redact(f"Discovery failed: {e}"))

    rows = summarize(cams)
    servers = sorted({ap.split("/")[1] for r in rows for ap in r["access_points"] if ap.startswith("hosts/")})
    if args.yaml:
        doc = {"defaults": {"stream": "sub"}, "cameras": []}
        for r in rows:
            dev = next((ap.split("DeviceIpint.")[1].split("/")[0] for ap in r["access_points"] if "DeviceIpint." in ap), None)
            if dev is None:
                continue
            doc["cameras"].append({"id": f"cam{int(dev):02d}", "device": int(dev), "name": r["name"], "role": "other"})
        print(f"# server name(s) for AXXON_SERVER_NAME: {', '.join(servers) or '?'}")
        print(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))
        return
    print(f"API path: {path}   server name(s) for AXXON_SERVER_NAME: {', '.join(servers) or '?'}\n")
    for r in rows:
        print(f"{r['display_id']:>4}  {r['name']}")
        for ap in r["access_points"]:
            print(f"        {ap}")


if __name__ == "__main__":
    main()
