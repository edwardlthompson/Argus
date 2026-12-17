"""Deterministic portfolio report view-model (no LLMs)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

from argus.models import RepoPlan, RepoStatus

_PREFIX_ORDER = ("SEC", "HYGIENE", "CI", "LINEAGE", "AGENT", "PROF", "OTHER")


def _raw(plan: RepoPlan) -> dict[str, Any]:
    return plan.repo.raw or {}


def _meta_line(plan: RepoPlan) -> str:
    raw = _raw(plan)
    lic = raw.get("license") if isinstance(raw.get("license"), dict) else None
    spdx = str((lic or {}).get("spdx_id") or "unknown")
    lang = str(raw.get("language") or "—")
    stars = int(raw.get("stargazers_count") or 0)
    if "open_issues_only" in raw:
        issues = int(raw.get("open_issues_only") or 0)
    else:
        issues = int(raw.get("open_issues_count") or 0)
        if "open_prs_count" in raw:
            issues = max(0, issues - int(raw.get("open_prs_count") or 0))
    prs = int(raw.get("open_prs_count") or 0)
    pushed = str(raw.get("pushed_at") or "")[:10] or "—"
    pr_bit = f" · {prs} open PRs" if prs else ""
    return (
        f"{lang} · ★{stars} · License: {spdx} · {issues} open issues"
        f"{pr_bit} · Last push {pushed}"
    )


def _gh_open_issues(plan: RepoPlan) -> int:
    """True GitHub Issues only (PRs stripped). GitHub's open_issues_count includes PRs."""
    raw = _raw(plan)
    if "open_issues_only" in raw:
        return int(raw.get("open_issues_only") or 0)
    total = int(raw.get("open_issues_count") or 0)
    if "open_prs_count" in raw:
        return max(0, total - int(raw.get("open_prs_count") or 0))
    return total


def _gh_open_prs(plan: RepoPlan) -> int:
    """Open pull requests (never counted as Issues in Priority)."""
    return int(_raw(plan).get("open_prs_count") or 0)


def _argus_open_count(plan: RepoPlan) -> int:
    return len(plan.auto_fixes) + len(plan.agent_fixes) + len(plan.human_fixes)


def _ci_failed(plan: RepoPlan) -> bool:
    raw = _raw(plan)
    if bool(raw.get("ci_latest_failed")):
        return True
    conclusion = str(raw.get("ci_latest_conclusion") or "").lower()
    if conclusion in {"failure", "timed_out"}:
        return True
    for m in (*plan.human_fixes, *plan.agent_fixes, *plan.auto_fixes):
        if m.fix.id == "CI-LATEST-FAILED":
            return True
    return False


def _ci_status(plan: RepoPlan) -> str:
    if _ci_failed(plan):
        return "failing"
    raw = _raw(plan)
    conclusion = str(raw.get("ci_latest_conclusion") or "").lower()
    if conclusion in {"success", "neutral", "skipped"}:
        return "passing"
    if raw.get("ci_has_workflows") and conclusion not in {"failure", "timed_out", "cancelled"}:
        return "passing"
    return "none"


def _pr_breakdown(plans: list[RepoPlan]) -> tuple[int, int, int]:
    dep = 0
    rel = 0
    feat = 0
    for p in plans:
        raw = _raw(p)
        total = _gh_open_prs(p)
        if any(k in raw for k in ("pr_dependabot", "pr_release", "pr_feature")):
            d = int(raw.get("pr_dependabot") or 0)
            r = int(raw.get("pr_release") or 0)
            f = int(raw.get("pr_feature") or 0)
            dep += d
            rel += r
            feat += f
        elif total > 0:
            feat += total
    return dep, rel, feat


def _pct_tone(pct: float) -> str:
    if pct >= 85.0:
        return "good"
    if pct >= 60.0:
        return "warn"
    return "bad"


def _gauge(label: str, count: int, total: int, subtitle: str) -> dict[str, Any]:
    pct = round(100.0 * count / total, 1) if total else 100.0
    circumference = 226.2  # 2 * pi * 36
    offset = round(circumference * (1.0 - min(100.0, max(0.0, pct)) / 100.0), 1)
    return {
        "label": label,
        "count": count,
        "total": total,
        "pct": pct,
        "tone": _pct_tone(pct),
        "subtitle": subtitle,
        "circumference": circumference,
        "offset": offset,
    }


def _needs_attention_listing(plan: RepoPlan) -> bool:
    """List repos with failing CI, Argus fixes, Issues, or open PRs."""
    return (
        _ci_failed(plan)
        or _argus_open_count(plan) > 0
        or _gh_open_issues(plan) > 0
        or _gh_open_prs(plan) > 0
    )


def _obpi_total(plan: RepoPlan, obpi: dict[str, int] | None) -> int:
    """Open Build Plan Items (open BUILD_PLAN rows + unchecked news-inbox entries)."""
    if not obpi:
        return 0
    return int(obpi.get(plan.repo.full_name.lower()) or 0)


def _urgency_key(
    plan: RepoPlan, obpi_total: int = 0
) -> tuple[int, int, int, int, str]:
    """Highest combined total first, then Issues, Argus fixes, PRs (name tiebreak)."""
    total = (
        _gh_open_issues(plan)
        + _gh_open_prs(plan)
        + _argus_open_count(plan)
        + obpi_total
    )
    return (
        -total,
        -_gh_open_issues(plan),
        -_argus_open_count(plan),
        -_gh_open_prs(plan),
        plan.repo.full_name.lower(),
    )


def _fix_prefix(fix_id: str) -> str:
    head = (fix_id or "").split("-", 1)[0].upper()
    return head if head in _PREFIX_ORDER[:-1] else "OTHER"


def _top_categories(plan: RepoPlan, *, limit: int = 3) -> list[dict[str, Any]]:
    scores = plan.score.category_scores or {}
    ranked = sorted(scores.items(), key=lambda kv: (-float(kv[1]), kv[0]))
    return [{"name": name, "score": score} for name, score in ranked[:limit]]


def _hbar(items: list[tuple[str, int | float]], *, limit: int = 8) -> list[dict[str, Any]]:
    top = items[:limit]
    peak = max((float(v) for _, v in top), default=1.0) or 1.0
    return [
        {"label": label, "value": value, "pct": round(100.0 * float(value) / peak, 1)}
        for label, value in top
    ]


def _rubric_means(plans: list[RepoPlan]) -> list[dict[str, Any]]:
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    for p in plans:
        for name, score in (p.score.category_scores or {}).items():
            key = str(name)
            sums[key] = sums.get(key, 0.0) + float(score)
            counts[key] = counts.get(key, 0) + 1
    rows = [
        (k, round(sums[k] / max(1, counts[k]), 1))
        for k in sums
    ]
    rows.sort(key=lambda kv: (-kv[1], kv[0]))
    return _hbar(rows, limit=10)


def _prefix_groups(fix_counts: dict[str, int]) -> list[dict[str, Any]]:
    buckets = {k: 0 for k in _PREFIX_ORDER}
    for fid, n in fix_counts.items():
        buckets[_fix_prefix(fid)] += int(n)
    total = sum(buckets.values()) or 1
    return [
        {
            "key": k,
            "label": k,
            "count": buckets[k],
            "pct": round(100.0 * buckets[k] / total, 1),
        }
        for k in _PREFIX_ORDER
        if buckets[k] or k != "OTHER"
    ]


def build_report_view(
    plans: list[RepoPlan],
    *,
    target_label: str,
    mode: str,
    report_banner: str | None = None,
    health_delta: dict[str, Any] | None = None,
    read_only: bool = False,
    pages_safe: bool = False,
    actions_unavailable: bool | None = None,
    obpi: dict[str, int] | None = None,
) -> dict[str, Any]:
    active = [p for p in plans if p.repo.status != RepoStatus.ARCHIVED]
    archived = [p for p in plans if p.repo.status == RepoStatus.ARCHIVED]
    auto_n = sum(len(p.auto_fixes) for p in plans)
    agent_n = sum(len(p.agent_fixes) for p in plans)
    human_n = sum(len(p.human_fixes) for p in plans)
    open_fixes = auto_n + agent_n + human_n

    if actions_unavailable is None:
        env = (os.environ.get("ARGUS_ACTIONS_UNAVAILABLE") or "").strip().lower()
        actions_unavailable = env in ("1", "true", "yes", "on")

    fix_counts: dict[str, int] = {}
    lang_counts: dict[str, int] = {}
    for p in plans:
        lang = str(_raw(p).get("language") or "Unknown")
        lang_counts[lang] = lang_counts.get(lang, 0) + 1
        for m in (*p.human_fixes, *p.agent_fixes, *p.auto_fixes):
            fix_counts[m.fix.id] = fix_counts.get(m.fix.id, 0) + 1
    top_fixes = sorted(fix_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]

    # Full active fleet, highest combined total first.
    fleet_plans = sorted(
        active, key=lambda p: _urgency_key(p, _obpi_total(p, obpi))
    )
    healthy_omitted = 0
    priority = fleet_plans  # grandma + spark helpers over full fleet
    fleet_rows: list[dict[str, Any]] = []
    ci_passing = 0
    ci_failing = 0
    hygiene_clean = 0
    zero_backlog = 0
    for p in fleet_plans:
        open_n = _argus_open_count(p)
        gh_issues = _gh_open_issues(p)
        gh_prs = _gh_open_prs(p)
        ci_stat = _ci_status(p)
        ci_fail = ci_stat == "failing"
        if ci_stat == "passing":
            ci_passing += 1
        elif ci_fail:
            ci_failing += 1
        if open_n == 0:
            hygiene_clean += 1
        bp_items = _obpi_total(p, obpi)
        backlog = gh_issues + gh_prs + open_n
        row_total = backlog + bp_items
        if backlog == 0 and not bp_items and not ci_fail:
            zero_backlog += 1

        if ci_fail:
            status_pill = "Fix CI"
            status_tone = "bad"
            filter_key = "red_ci"
        elif gh_issues > 0:
            status_pill = "Open Issues"
            status_tone = "warn"
            filter_key = "needs_action"
        elif open_n > 0:
            status_pill = "Hygiene Fix"
            status_tone = "warn"
            filter_key = "needs_action"
        elif gh_prs > 0:
            status_pill = "PR Backlog"
            status_tone = "info"
            filter_key = "needs_action"
        else:
            status_pill = "Clean"
            status_tone = "good"
            filter_key = "clean"

        pushed_at = str(_raw(p).get("pushed_at") or "")[:10] or "—"
        url = p.repo.html_url or f"https://github.com/{p.repo.full_name}"
        fleet_rows.append(
            {
                "full_name": p.repo.full_name,
                "name": p.repo.name,
                "url": url,
                "status": p.repo.status.value,
                "lang": str(_raw(p).get("language") or "—"),
                "open_fixes": open_n,
                "issues": gh_issues,
                "prs": gh_prs,
                "gh_issues": gh_issues,
                "gh_prs": gh_prs,
                "ci_status": ci_stat,
                "ci_failed": ci_fail,
                "pushed_at": pushed_at,
                "backlog": backlog,
                "bp_items": bp_items,
                "total": row_total,
                "status_pill": status_pill,
                "status_tone": status_tone,
                "filter_key": filter_key,
            }
        )

    active_n = len(active)
    ci_total = ci_passing + ci_failing
    ci_pass_pct = round(100.0 * ci_passing / ci_total, 1) if ci_total else 100.0
    hygiene_clean_pct = round(100.0 * hygiene_clean / active_n, 1) if active_n else 100.0
    zero_backlog_pct = round(100.0 * zero_backlog / active_n, 1) if active_n else 100.0
    pr_dep, pr_rel, pr_feat = _pr_breakdown(active)

    # Top-5 "Fix These First" public-safe priority cards (no security fix titles).
    target_first: list[dict[str, Any]] = []
    for row in fleet_rows:
        if not (
            row["ci_failed"]
            or row["issues"]
            or row["open_fixes"]
            or row["prs"]
            or row["bp_items"]
        ):
            continue
        reasons: list[dict[str, str]] = []
        if row["ci_failed"]:
            reasons.append({"text": "Red CI", "tone": "bad"})
        if row["issues"]:
            n = row["issues"]
            reasons.append({"text": f"{n} Open Issue{'s' if n != 1 else ''}", "tone": "warn"})
        if row["open_fixes"]:
            n = row["open_fixes"]
            reasons.append({"text": f"{n} Open Fix{'es' if n != 1 else ''}", "tone": "warn"})
        if row["prs"]:
            n = row["prs"]
            reasons.append({"text": f"{n} Open PR{'s' if n != 1 else ''}", "tone": "info"})
        if row["bp_items"]:
            n = row["bp_items"]
            reasons.append(
                {"text": f"{n} Build Plan Item{'s' if n != 1 else ''}", "tone": "warn"}
            )
        base_url = row["url"].rstrip("/")
        target_first.append(
            {
                "rank": len(target_first) + 1,
                "name": row["name"],
                "full_name": row["full_name"],
                "url": base_url,
                "prs_url": f"{base_url}/pulls",
                "issues_url": f"{base_url}/issues",
                "actions_url": f"{base_url}/actions",
                "ci_status": row["ci_status"],
                "ci_failed": row["ci_failed"],
                "issues": row["issues"],
                "prs": row["prs"],
                "open_fixes": row["open_fixes"],
                "bp_items": row["bp_items"],
                "total": row["total"],
                "reasons": reasons,
            }
        )
        if len(target_first) >= 5:
            break

    # Top-8 backlog stacked bar data (now includes Open Build Plan Items).
    backlog_candidates = [r for r in fleet_rows if r["total"] > 0]
    backlog_candidates.sort(
        key=lambda r: (
            -r["total"],
            -r["issues"],
            -r["open_fixes"],
            -r["bp_items"],
            r["name"].lower(),
        )
    )
    backlog_top = backlog_candidates[:8]
    peak_backlog = max((r["total"] for r in backlog_top), default=1) or 1
    backlog_top8: list[dict[str, Any]] = []
    for r in backlog_top:
        backlog_top8.append(
            {
                "name": r["name"],
                "url": r["url"],
                "issues": r["issues"],
                "prs": r["prs"],
                "open_fixes": r["open_fixes"],
                "bp_items": r["bp_items"],
                "total": r["total"],
                "issues_w": round(100.0 * r["issues"] / peak_backlog, 1),
                "fixes_w": round(100.0 * r["open_fixes"] / peak_backlog, 1),
                "prs_w": round(100.0 * r["prs"] / peak_backlog, 1),
                "bp_w": round(100.0 * r["bp_items"] / peak_backlog, 1),
            }
        )

    health_gauges = [
        _gauge("CI Pass Rate", ci_passing, ci_total, f"{ci_passing}/{ci_total} workflows green"),
        _gauge("Hygiene Clean", hygiene_clean, active_n, f"{hygiene_clean}/{active_n} repos at 0 fixes"),
        _gauge("Zero Backlog", zero_backlog, active_n, f"{zero_backlog}/{active_n} repos all-clear"),
    ]

    assessment = [
        f"Portfolio size: {len(plans)} repositories "
        f"({len(active)} non-archived, {len(archived)} archived).",
        f"{open_fixes} open Argus fixes ({human_n} human-class).",
    ]
    if top_fixes:
        assessment.append(
            "Most common open fix ids: "
            + ", ".join(f"`{fid}`×{n}" for fid, n in top_fixes[:5])
            + "."
        )
    else:
        assessment.append("No open Argus fix matches — fleet looks clean on matched rules.")
    pr_total = sum(_gh_open_prs(p) for p in active)
    issue_total = sum(_gh_open_issues(p) for p in active)
    bp_total = sum(_obpi_total(p, obpi) for p in active)
    grand_total = issue_total + pr_total + open_fixes + bp_total
    if pr_total or issue_total:
        assessment.append(
            f"GitHub surface: {issue_total} Issues + {pr_total} open PRs "
            "(PRs are never counted as Issues)."
        )
    if health_delta:
        assessment.append(
            f"This run health delta: open fixes "
            f"{(health_delta.get('totals_before') or {}).get('open_fixes')}→"
            f"{(health_delta.get('totals_after') or {}).get('open_fixes')} "
            f"(Δ {health_delta.get('delta_open_fixes')})."
        )
    if actions_unavailable:
        assessment.append(
            "GitHub Actions unavailable (free-tier / no paid minutes) — local path in use."
        )

    grandma: list[dict[str, Any]] = []
    if not pages_safe:
        for p in priority:
            if not p.human_fixes:
                continue
            m = p.human_fixes[0]
            grandma.append(
                {
                    "index": len(grandma) + 1,
                    "title": f"{m.fix.title} ({p.repo.name})",
                    "why": m.fix.why,
                    "steps": (m.fix.human_steps or "").strip(),
                    "gate": m.fix.gate or "Steps above are complete.",
                    "url": p.repo.html_url or f"https://github.com/{p.repo.full_name}",
                }
            )
            if len(grandma) >= 5:
                break

    fix_total = open_fixes or 1
    prefixes = _prefix_groups(fix_counts)
    rubric = _rubric_means(plans)
    return {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        "generated_at_iso": datetime.now(UTC).isoformat(),
        "target_label": target_label,
        "mode": mode,
        "read_only": read_only,
        "pages_safe": pages_safe,
        "actions_unavailable": bool(actions_unavailable),
        "report_banner": report_banner,
        "health_delta": health_delta,
        "stats": {
            "repos": len(plans),
            "active": len(active),
            "archived": len(archived),
            "open_fixes": open_fixes,
            "human_fixes": human_n,
            "auto_fixes": auto_n,
            "agent_fixes": agent_n,
            "open_issues": issue_total,
            "open_prs": pr_total,
            "pr_dependabot": pr_dep,
            "pr_release": pr_rel,
            "pr_feature": pr_feat,
            "ci_passing": ci_passing,
            "ci_failing": ci_failing,
            "ci_total": ci_total,
            "ci_pass_pct": ci_pass_pct,
            "hygiene_clean": hygiene_clean,
            "hygiene_clean_pct": hygiene_clean_pct,
            "zero_backlog": zero_backlog,
            "zero_backlog_pct": zero_backlog_pct,
            "build_plan_items": bp_total,
            "grand_total": grand_total,
        },
        "charts": {
            "health_gauges": health_gauges,
            "backlog_top8": backlog_top8,
            "fix_classes": [
                {
                    "key": "auto",
                    "label": "Auto-safe",
                    "count": auto_n,
                    "pct": round(100.0 * auto_n / fix_total, 1),
                },
                {
                    "key": "agent",
                    "label": "Agent",
                    "count": agent_n,
                    "pct": round(100.0 * agent_n / fix_total, 1),
                },
                {
                    "key": "human",
                    "label": "Human",
                    "count": human_n,
                    "pct": round(100.0 * human_n / fix_total, 1),
                },
            ],
            "prefix_groups": prefixes,
            "rubric_means": rubric,
            "top_fixes": _hbar([(a, b) for a, b in top_fixes]),
            "languages": _hbar(
                sorted(lang_counts.items(), key=lambda kv: (-kv[1], kv[0])), limit=8
            ),
        },
        "assessment_bullets": assessment,
        "healthy_omitted": healthy_omitted,
        "target_first": target_first,
        "priority_cards": fleet_rows[:12],  # first 12 fleet rows
        "fleet": fleet_rows,
        "archived_cards": [
            {
                "name": p.repo.name,
                "full_name": p.repo.full_name,
                "url": p.repo.html_url or f"https://github.com/{p.repo.full_name}",
                "meta": _meta_line(p),
            }
            for p in archived
        ],
        "grandma_tasks": grandma,
        "strong": [
            "Argus covers mechanical hygiene via gated auto_safe + YOLO handlers.",
            "YOLO merges chore(argus) / Dependabot (all bump levels, CI green); never force-push.",
            "Full weakness detail stays private (argus-history); Pages stay sanitized.",
        ],
        "issues_blurb": (
            "Fleet lists every active repo, sorted by GitHub Issues, then Argus fixes, then open PRs. "
            "Issues and PRs stay in separate columns — GitHub’s open_issues_count wrongly "
            "includes PRs; Argus strips that. `argus explain owner/name` dumps one repo."
        ),
    }
