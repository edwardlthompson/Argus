"""Scan local repo BUILD_PLAN.md + docs/NEWS_INBOX.md for Open Build Plan Items (OBPI).

OBPI = open BUILD_PLAN rows (🔲) + unchecked news-inbox entries (- [ ]), so the
dashboard total reflects every task an agent or human still has to close.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

OPEN_ROW = "🔲"
NEWS_OPEN = "- [ ]"
COUNT_FILE = "buildplan_counts.json"


def count_build_plan_open(text: str) -> int:
    """Count 🔲 open rows. ✅ done and ❌ blocked markers are not open work."""
    return sum(1 for line in text.splitlines() if OPEN_ROW in line)


def count_news_open(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.lstrip().startswith(NEWS_OPEN))


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _find(candidates: tuple[Path, ...]) -> Path | None:
    for c in candidates:
        if c.is_file():
            return c
    return None


def scan_repo(local_dir: Path) -> dict[str, int]:
    board = _find((local_dir / "BUILD_PLAN.md", local_dir / "docs" / "BUILD_PLAN.md"))
    news = _find((local_dir / "docs" / "NEWS_INBOX.md", local_dir / "NEWS_INBOX.md"))
    bp_open = count_build_plan_open(_read(board)) if board else 0
    news_open = count_news_open(_read(news)) if news else 0
    return {
        "build_plan": bp_open,
        "news_inbox": news_open,
        "total": bp_open + news_open,
    }


def scan_portfolio(roots: dict[str, str]) -> dict[str, Any]:
    """roots maps full_name -> local path. Missing folders are reported, not invented."""
    repos: dict[str, dict[str, Any]] = {}
    for full_name, raw_path in roots.items():
        d = Path(raw_path)
        if not d.is_dir():
            repos[full_name.lower()] = {"missing": True, "build_plan": 0, "news_inbox": 0, "total": 0}
            continue
        counts = scan_repo(d)
        repos[full_name.lower()] = {"missing": False, **counts}
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "repos": repos,
        "totals": {
            key: sum(v.get(key, 0) for v in repos.values())
            for key in ("build_plan", "news_inbox", "total")
        },
    }


def write_counts(payload: dict[str, Any], dist_dir: Path) -> Path:
    dist_dir.mkdir(parents=True, exist_ok=True)
    out = dist_dir / COUNT_FILE
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out


def load_counts(dist_dir: Path) -> dict[str, Any]:
    p = dist_dir / COUNT_FILE
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def per_repo(payload: dict[str, Any]) -> dict[str, int]:
    return {
        name.lower(): int((entry or {}).get("total") or 0)
        for name, entry in (payload.get("repos") or {}).items()
    }
