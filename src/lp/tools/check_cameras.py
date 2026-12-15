"""Open every configured camera once and print a status table (no browser needed)."""

from __future__ import annotations

import argparse
import sys
import time

from lp.core.config import ConfigError, load_cameras, load_env
from lp.core.redact import setup_logging
from lp.ingest.stream import StreamWorker


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", default="config/cameras.yaml")
    p.add_argument("--env-file", default=None)
    p.add_argument("--only", default="")
    p.add_argument("--seconds", type=float, default=8.0, help="how long to watch each stream")
    args = p.parse_args()

    setup_logging()
    load_env(args.env_file)
    only = {s.strip() for s in args.only.split(",") if s.strip()} or None
    try:
        cams = load_cameras(args.config, only_ids=only)
    except ConfigError as e:
        p.error(str(e))

    workers = [StreamWorker(c, start_delay=i * 0.3) for i, c in enumerate(cams)]
    for w in workers:
        w.start()
    time.sleep(args.seconds + 0.3 * len(cams))
    for w in workers:
        w.stop()

    ok = 0
    print(f"\n{'id':<8} {'state':<11} {'resolution':<11} {'codec':<6} {'fps':>5}  name / error")
    for w in workers:
        s = w.get_status()
        age = s["last_frame_age_s"]
        live = s["frames"] > 0 and age is not None and age < 5
        ok += live
        res = f"{s['width']}x{s['height']}" if s["width"] else "-"
        note = s["name"] if live else f"{s['name']}  !! {s['last_error'] or s['state']}"
        print(f"{s['camera_id']:<8} {'LIVE' if live else s['state']:<11} {res:<11} {s['codec'] or '-':<6} "
              f"{s['fps'] or 0:>5}  {note}")
    print(f"\n{ok}/{len(workers)} cameras delivering frames")
    sys.exit(0 if ok == len(workers) else 1)


if __name__ == "__main__":
    main()
