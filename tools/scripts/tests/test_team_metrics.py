"""tools/scripts/team-metrics.py fetches PRs in small windows of creation time (issue #714).

One request for every PR with its reviews and checks timed out at GitHub (502/504) once the repository had a few hundred
PRs, so the status page stopped updating on 2 Nov. These tests stand in for `gh` and check that no request asks for
more than PR_PAGE PRs, that a full answer is split until nothing is missed, and that a failing gh says why."""

from __future__ import annotations

import importlib.util
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "team-metrics.py"
_spec = importlib.util.spec_from_file_location("team_metrics", SCRIPT)
metrics = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(metrics)

SINCE = datetime(2026, 10, 6, tzinfo=UTC)
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def _created_range(args: list[str]) -> tuple[datetime, datetime]:
    query = args[args.index("--search") + 1].removeprefix("created:")
    a, b = query.split("..")
    return (datetime.fromisoformat(a.replace("Z", "+00:00")), datetime.fromisoformat(b.replace("Z", "+00:00")))


def fake_github(monkeypatch, created: list[datetime]) -> list[list[str]]:
    """A stand-in `gh pr list --search created:A..B --limit N` over PRs created at the given times (number = index + 1)."""
    calls: list[list[str]] = []

    def gh(args):
        calls.append(args)
        start, last = _created_range(args)
        limit = int(args[args.index("--limit") + 1])
        hits = [{"number": i + 1, "createdAt": t} for i, t in enumerate(created) if start <= t <= last]
        return hits[:limit]

    monkeypatch.setattr(metrics, "gh", gh)
    return calls


def test_every_pr_is_found_and_no_request_asks_for_more_than_a_page(monkeypatch):
    created = [SINCE + timedelta(hours=3 * i) for i in range(400)]  # 400 PRs, 8 a day, up to 25 Nov
    created += [datetime(2026, 11, 20, 9, tzinfo=UTC) + timedelta(minutes=i) for i in range(130)]  # a busy morning
    calls = fake_github(monkeypatch, created)
    prs = metrics.all_prs(SINCE, NOW)
    assert [p["number"] for p in prs] == list(range(1, len(created) + 1))
    assert all(int(c[c.index("--limit") + 1]) <= metrics.PR_PAGE for c in calls)
    assert all(c[c.index("--json") + 1] == metrics.PR_FIELDS for c in calls)  # reviews and checks in every request


def test_windows_do_not_overlap_so_a_pr_on_an_edge_is_counted_once(monkeypatch):
    edge = SINCE + metrics.PR_WINDOW  # exactly where one window ends and the next starts
    fake_github(monkeypatch, [edge, edge + timedelta(seconds=1), edge - timedelta(seconds=1)])
    assert [p["number"] for p in metrics.all_prs(SINCE, NOW)] == [1, 2, 3]


def test_a_burst_that_cannot_be_split_stops_with_a_clear_error(monkeypatch):
    burst = datetime(2026, 11, 20, 9, tzinfo=UTC)
    fake_github(monkeypatch, [burst] * metrics.PR_PAGE)
    with pytest.raises(RuntimeError, match="cannot split further"):
        metrics.all_prs(SINCE, NOW)


def test_a_failing_gh_is_retried_and_its_error_reaches_the_log(monkeypatch, capsys):
    tries = []

    def run(cmd, **kwargs):
        tries.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="HTTP 504: Gateway Timeout")

    monkeypatch.setattr(metrics.subprocess, "run", run)
    monkeypatch.setattr(metrics.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="failed 3 times"):
        metrics.gh(["pr", "list", "-R", "x/y"])
    assert len(tries) == metrics.GH_TRIES
    assert "HTTP 504: Gateway Timeout" in capsys.readouterr().err


def test_a_retry_that_succeeds_returns_its_answer(monkeypatch):
    answers = iter(
        [
            subprocess.CompletedProcess([], 1, stdout="", stderr="HTTP 502"),
            subprocess.CompletedProcess([], 0, stdout='[{"number": 1}]', stderr=""),
        ]
    )
    monkeypatch.setattr(metrics.subprocess, "run", lambda cmd, **kw: next(answers))
    monkeypatch.setattr(metrics.time, "sleep", lambda s: None)
    assert metrics.gh(["pr", "list"]) == [{"number": 1}]
