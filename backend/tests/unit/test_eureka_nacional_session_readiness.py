"""Offline tests for the zero-request session readiness check and the coverage summary.

The passive preflight only observes GET requests (contracts document, user configuration);
the feed is a POST whose token the provider validates. Before any paid feed request, the
habitual tab must show a recent, accepted feed request of the configured profile."""

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_en01 as en01
from licitaciones_freshness import BOGOTA

CUTOFF = datetime(2026, 11, 28, 21, 27, tzinfo=BOGOTA)
PROFILE = "1234567"


def state(**changes):
    base = {
        "origin_ok": True,
        "client_ready": True,
        "csrf_meta": True,
        "feed_requests_seen": 3,
        "other_profile_seen": False,
        "buffer_full": False,
        "last_feed": {"seconds_ago": 40, "status": 200, "profile_matches": True},
    }
    return {**base, **changes}


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({}, None),
        (
            {"last_feed": {"seconds_ago": 40, "status": 419, "profile_matches": True}},
            "last_feed_request_rejected",
        ),
        (
            {"last_feed": {"seconds_ago": 4000, "status": 200, "profile_matches": True}},
            "feed_request_too_old",
        ),
        ({"last_feed": None, "feed_requests_seen": 0}, "no_recent_feed_request"),
        ({"last_feed": None, "buffer_full": True}, "buffer_full_reload_tab"),
        ({"other_profile_seen": True}, "profile_changed"),
        (
            {"last_feed": {"seconds_ago": 40, "status": 200, "profile_matches": False}},
            "profile_changed",
        ),
        (
            {"last_feed": {"seconds_ago": 40, "status": None, "profile_matches": True}},
            "feed_status_unavailable",
        ),
        ({"client_ready": False}, "invalid_tab"),
        ({"csrf_meta": False}, "csrf_meta_missing"),
    ],
)
def test_readiness_decision(changes, reason):
    verdict = en01.session_readiness(state(**changes))

    assert verdict["ready"] is (reason is None)
    assert verdict["reason"] == reason


def test_readiness_never_returns_token_or_profile_values():
    verdict = en01.session_readiness(state())

    assert set(verdict) == {
        "ready",
        "reason",
        "feed_requests_seen",
        "buffer_full",
        "csrf_meta",
        "last_feed",
    }
    assert PROFILE not in json.dumps(verdict)


def run_with_page(tmp_path, monkeypatch, page_state):
    calls = []
    rows = [
        {
            "idContrato": n,
            "id_fuente_contract": 3,
            "idUltimaFase": f"CO1.NTC.{n}",
            "CodigoProceso": f"S-{n}",
            "TextoDepartamento": "Boyacá",
            "Objeto": "Adquisición de papelería y útiles de oficina",
            "FechaPublicacion": "2026-11-27 18:25:00",
            "FechaVencimiento": "2026-12-01 09:00:00",
            "Link": f"https://community.secop.gov.co/Public/?noticeUID=CO1.NTC.{n}",
        }
        for n in range(1, 4)
    ]

    def post(path, payload):
        calls.append(path)
        return {"count": len(rows), "data": rows}

    page = SimpleNamespace(evaluate=Mock(return_value=page_state))
    monkeypatch.setattr(en01, "check_session", Mock(side_effect=lambda c, *a, **k: c.post("p", {})))
    client = SimpleNamespace(
        post=post, page=page, profile_id=PROFILE, deadline=time.monotonic() + 360, requests=0
    )
    args = SimpleNamespace(
        discovery_pages=1,
        documents=1,
        processes=5,
        recent_days=2,
        discovery_only=True,
        include_secop1=False,
        secop1_processes=0,
    )
    code = en01.run(client, args, None, tmp_path, now=CUTOFF)
    return code, calls, page


def test_stale_token_stops_before_any_request(tmp_path, monkeypatch):
    stale = state(last_feed={"seconds_ago": 40, "status": 419, "profile_matches": True})

    code, calls, page = run_with_page(tmp_path, monkeypatch, stale)

    assert code != 0
    assert calls == []  # no paid request at all
    errors = json.loads((tmp_path / "errors.json").read_text(encoding="utf-8"))
    assert errors[0]["code"] == "session_not_ready"
    assert not (tmp_path.parent / en01.streaming.MARKER_NAME).exists()  # safe close
    assert page.evaluate.call_args.args[1] == {"profile": PROFILE}


def test_profile_change_stops_before_any_request(tmp_path, monkeypatch):
    code, calls, _ = run_with_page(tmp_path, monkeypatch, state(other_profile_seen=True))

    assert code != 0
    assert calls == []


def test_ready_session_proceeds_and_records_readiness_and_coverage(tmp_path, monkeypatch):
    code, calls, _ = run_with_page(tmp_path, monkeypatch, state())

    assert code == 0
    assert calls  # the health probe and the feed page
    discovery = json.loads((tmp_path / "processes.json").read_text(encoding="utf-8"))
    assert discovery["session_readiness"]["ready"] is True
    coverage = discovery["coverage"]
    assert coverage["newest_published_seen"] == "2026-11-27T18:25-05:00"
    assert coverage["interval_without_observed_notices_hours"] == 27.0
    assert coverage["provider_delay"] == "not_asserted_without_evidence"


def test_coverage_separates_depth_newest_notice_and_empty_interval():
    discovery = {
        "stop_reason": "window_start_reached",
        "processes": [
            {"published_at": "2026-11-26T00:00:00"},
            {"published_at": "2026-11-27T18:25:00"},
        ],
    }

    coverage = en01.coverage_summary(discovery, CUTOFF, 2)

    assert coverage["window_start"] == (CUTOFF - timedelta(days=2)).isoformat(timespec="minutes")
    assert coverage["pagination_depth_reached_window_start"] is True
    # Date-only values (00:00) are not reliable moments: they never prove depth.
    assert coverage["oldest_published_seen"] == "2026-11-27T18:25-05:00"
    assert coverage["newest_published_seen"] == "2026-11-27T18:25-05:00"
    assert coverage["interval_without_observed_notices_hours"] == 27.0


def test_coverage_without_depth_is_not_declared_complete():
    discovery = {
        "stop_reason": "page_budget",
        "processes": [{"published_at": "2026-11-28T10:00:00"}],
    }

    coverage = en01.coverage_summary(discovery, CUTOFF, 2)

    assert coverage["pagination_depth_reached_window_start"] is False


def test_national_default_window_is_three_days_and_configurable(monkeypatch, tmp_path):
    from contextlib import nullcontext

    monkeypatch.setenv("LICITACIONES_PROFILE_ID", PROFILE)
    monkeypatch.setitem(
        sys.modules, "playwright.sync_api", SimpleNamespace(sync_playwright=nullcontext)
    )
    monkeypatch.setattr(en01, "OUTPUT_ROOT", tmp_path / "runs")
    for name in ("settings_for_run", "connect_browser", "find_page"):
        monkeypatch.setattr(en01, name, Mock())
    run = Mock(return_value=0)
    monkeypatch.setattr(en01, "run", run)

    assert en01.main(["--exploratory", "--discovery-only"]) == 0
    assert run.call_args.args[1].recent_days == en01.NATIONAL_RECENT_DAYS == 3
    assert en01.main(["--exploratory", "--discovery-only", "--recent-days", "2"]) == 0
    assert run.call_args.args[1].recent_days == 2
    # The regional freshness default is untouched.
    import licitaciones_freshness

    assert licitaciones_freshness.DEFAULT_RECENT_DAYS == 7
