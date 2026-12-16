"""Write the site's data files.

  python build.py          today's headlines and a random archive pool -> data/  (GitHub runs this every hour)
  python build.py --ages   archive sets for every age on the Age picker -> ages/  (GitHub runs this once a day)
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import feeds

HERE = Path(__file__).parent


def write(path, payload):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def build_headlines(stamp):
    feeds.ARCHIVE_PER_SOURCE = 20  # a larger pool; the page shows 5 at random per publication on each refresh
    headlines = feeds.get_headlines()
    archive = feeds.get_archive()
    write(HERE / "data" / "headlines.json", {"updated": stamp, "groups": headlines})
    write(HERE / "data" / "archive.json", {"updated": stamp, "groups": archive})
    for h, a in zip(headlines, archive):
        print(f"{h['source']}: {len(h['items'])} headlines, {len(a['items'])} archive articles")
    if not any(g["items"] for g in headlines):
        sys.exit("No headlines fetched; not publishing an empty site.")


def build_ages(stamp):
    feeds.ARCHIVE_PER_SOURCE = 10  # per publication and age; the page shows 5 at random
    ages = {}
    for unit, (_, numbers, _) in feeds.AGES.items():
        for n in numbers:
            groups = feeds.get_archive((unit, n))
            ages[f"{unit}-{n}"] = groups
            print(f"{n} {unit}: " + ", ".join(f"{g['source'].split()[-1]} {len(g['items'])}" for g in groups))
            time.sleep(2)  # pace the requests to Google News
    if not any(g["items"] for groups in ages.values() for g in groups):
        sys.exit("No dated archive articles fetched; keeping the previous set.")
    write(HERE / "ages" / "archive-ages.json", {"updated": stamp, "ages": ages})


if __name__ == "__main__":
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    build_ages(now) if "--ages" in sys.argv else build_headlines(now)
