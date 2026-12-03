"""Fetch today's headlines and an archive pool, and write them as the site's data files.

Run by GitHub Actions every hour (see .github/workflows/publish.yml). Locally: python build.py
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import feeds

feeds.ARCHIVE_PER_SOURCE = 20  # a larger pool; the page shows 5 at random per publication on each refresh
OUT = Path(__file__).with_name("data")


def main():
    OUT.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    headlines = feeds.get_headlines()
    archive = feeds.get_archive()
    (OUT / "headlines.json").write_text(json.dumps({"updated": stamp, "groups": headlines}), encoding="utf-8")
    (OUT / "archive.json").write_text(json.dumps({"updated": stamp, "groups": archive}), encoding="utf-8")
    for h, a in zip(headlines, archive):
        print(f"{h['source']}: {len(h['items'])} headlines, {len(a['items'])} archive articles")
    if not any(g["items"] for g in headlines):
        sys.exit("No headlines fetched; not publishing an empty site.")


if __name__ == "__main__":
    main()
