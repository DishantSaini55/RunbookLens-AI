"""Upload the sample documents to a running server.

python scripts/seed_documents.py [--api http://127.0.0.1:8000]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

SAMPLES = Path(__file__).resolve().parents[1] / "sample_data"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    paths = sorted(p for p in SAMPLES.rglob("*") if p.is_file() and p.name != "README.md")
    files = [("files", (path.name, path.read_bytes())) for path in paths]
    try:
        response = httpx.post(f"{args.api}/api/v1/documents", files=files, timeout=120)
        response.raise_for_status()
    except httpx.HTTPError as error:
        print(f"Upload failed: {error}", file=sys.stderr)
        return 1
    failed = False
    for item in response.json()["items"]:
        duplicate = (item["error"] or {}).get("code") == "duplicate_document"
        failed |= not (item["accepted"] or duplicate)
        state = "queued" if item["accepted"] else item["error"]["message"]
        print(f"{item['filename']}: {state}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
