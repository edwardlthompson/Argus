"""Write buildplan_counts.json from local BUILD_PLAN.md + docs/NEWS_INBOX.md files.

Usage:
    python scripts/scan-buildplan.py --roots roots.json
    python scripts/scan-buildplan.py            # auto-discover local checkouts

`roots.json` is {"owner/repo": "C:/path/to/checkout", ...}. Auto-discover reads
`argus-history/local-roots.json` if present, else scans the Argus runner's sibling
folders by repo name. Missing folders are recorded, never guessed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from argus.buildplan_scan import scan_portfolio, write_counts  # noqa: E402
from argus.paths import DIST_DIR  # noqa: E402


def _auto_roots() -> dict[str, str]:
    roots: dict[str, str] = {}
    for candidate in (
        Path("argus-history/local-roots.json"),
        Path.home() / "argus-history" / "local-roots.json",
    ):
        if candidate.is_file():
            data = json.loads(candidate.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                roots.update({str(k): str(v) for k, v in data.items()})
    return roots


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--roots", type=Path, help="JSON map of owner/repo -> local path")
    ap.add_argument("--out", type=Path, default=None, help="Output dir (default: dist/)")
    ap.add_argument("--json", action="store_true", help="Print the payload")
    args = ap.parse_args(argv)

    roots: dict[str, str] = {}
    if args.roots:
        data = json.loads(args.roots.read_text(encoding="utf-8"))
        roots = {str(k): str(v) for k, v in data.items()}
    else:
        roots = _auto_roots()
    if not roots:
        print("No repo roots configured; nothing scanned.")
        return 0

    payload = scan_portfolio(roots)
    out = write_counts(payload, args.out or DIST_DIR)
    print(f"Wrote {out} ({payload['totals']['total']} OBPI across {len(roots)} repos)")
    if args.json:
        print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
