from __future__ import annotations

from pathlib import Path

from argus.buildplan_scan import (
    count_build_plan_open,
    count_news_open,
    load_counts,
    per_repo,
    scan_portfolio,
    scan_repo,
)


def test_count_open_rows_only_marks_open():
    text = "\n".join(
        [
            "| 🔲 open task |",
            "| ✅ done task |",
            "| ❌ blocked task |",
            "plain text",
        ]
    )
    assert count_build_plan_open(text) == 1


def test_count_news_open_ignores_checked():
    text = "- [ ] open item\n- [x] done item\n  - [ ] nested open\n"
    assert count_news_open(text) == 2


def test_scan_repo_combines_board_and_news(tmp_path: Path):
    (tmp_path / "BUILD_PLAN.md").write_text("🔲 a\n🔲 b\n✅ c\n", encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "NEWS_INBOX.md").write_text("- [ ] n1\n- [x] n2\n", encoding="utf-8")
    assert scan_repo(tmp_path) == {"build_plan": 2, "news_inbox": 1, "total": 3}


def test_scan_repo_docs_build_plan_fallback(tmp_path: Path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "BUILD_PLAN.md").write_text("🔲 only\n", encoding="utf-8")
    assert scan_repo(tmp_path)["build_plan"] == 1


def test_scan_repo_missing_board_is_zero(tmp_path: Path):
    assert scan_repo(tmp_path) == {"build_plan": 0, "news_inbox": 0, "total": 0}


def test_scan_portfolio_flags_missing_folders(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "BUILD_PLAN.md").write_text("🔲 x\n", encoding="utf-8")
    payload = scan_portfolio(
        {"acme/repo": str(repo), "acme/ghost": str(tmp_path / "nope")}
    )
    assert payload["repos"]["acme/repo"]["total"] == 1
    assert payload["repos"]["acme/ghost"]["missing"] is True
    assert payload["totals"]["total"] == 1


def test_counts_round_trip_and_per_repo(tmp_path: Path):
    from argus.buildplan_scan import write_counts

    payload = {"repos": {"Acme/Repo": {"total": 7}}, "totals": {"total": 7}}
    write_counts(payload, tmp_path)
    loaded = load_counts(tmp_path)
    assert per_repo(loaded) == {"acme/repo": 7}
    assert load_counts(tmp_path / "missing") == {}
