"""Feed freshness from stored run metadata only; cases taken from the EN-01 history."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_feed_freshness as freshness
import eureka_nacional_panel as panel
import eureka_nacional_ui_run as ui_run

CAL = freshness.load_calendar()


@pytest.mark.parametrize(
    ("newest", "start", "level"),
    [
        # Real runs of the history.
        ("2026-11-27T18:25", "2026-11-29T01:30-05:00", "informativo"),  # Sunday night
        ("2026-11-27T18:25", "2026-11-28T10:06-05:00", "informativo"),  # Saturday morning
        ("2026-11-26T18:26", "2026-11-26T22:58-05:00", "informativo"),  # weekday night
        ("2026-11-24T10:02", "2026-11-24T10:10-05:00", "al_dia"),  # business hours
        ("2026-11-24T11:06", "2026-11-24T11:30-05:00", "al_dia"),
        # Abnormal: business hours and still on the previous evening / previous week.
        ("2026-11-23T18:25", "2026-11-24T11:00-05:00", "advertencia"),
        ("2026-11-27T18:25", "2026-11-30T10:00-05:00", "advertencia"),
        # Outside business hours but older than the last business afternoon.
        ("2026-11-26T12:00", "2026-11-28T10:00-05:00", "advertencia"),
        # Fixed holiday (Tuesday 8 December): treated as non-business.
        ("2026-12-07T18:20", "2026-12-08T11:00-05:00", "informativo"),
    ],
)
def test_levels_follow_the_observed_pattern(newest, start, level):
    assert freshness.assess(newest, start, CAL)["level"] == level


def test_messages_use_real_dates_and_never_claim_a_provider_failure():
    info = freshness.assess("2026-11-27T18:25", "2026-11-29T01:30-05:00", CAL)
    warning = freshness.assess("2026-11-27T18:25", "2026-11-30T10:00-05:00", CAL)

    assert "viernes 27-11-2026 18:25" in info["message"]
    assert "domingo 29-11-2026 01:30" in info["message"]
    assert "31,1 h" in info["message"]
    assert "después de las 09:00" in info["message"]
    assert "no una garantía" in info["message"]
    assert "podría estar pendiente de actualización" in warning["message"]
    assert "no indica por sí solo una falla" in warning["message"]
    for result in (info, warning):
        assert "falló" not in result["message"]
        assert result["requests"] == 0
    assert warning["reference_business_moment"] == "2026-11-30T10:00-05:00"
    assert info["reference_business_moment"] == "2026-11-27T18:30-05:00"


def test_missing_metadata_is_explicit():
    assert freshness.assess(None, "2026-11-29T01:30-05:00", CAL)["level"] == "sin_datos"


def test_run_status_attaches_freshness_from_stored_coverage(tmp_path):
    runs = tmp_path / "runs" / panel.PANEL_DIR / ui_run.RUNS_DIR
    runs.mkdir(parents=True)
    (runs / "20261129T013046.json").write_text(
        json.dumps(
            {
                "run_id": "20261129T013046",
                "status": "finalizada",
                "started_at": "2026-11-29T01:30:46-05:00",
                "coverage": {
                    "newest_published_seen": "2026-11-27T18:25-05:00",
                    "window_end": "2026-11-29T01:30-05:00",
                },
            }
        )
    )
    status = ui_run.RunController(tmp_path / "runs").status()

    assert status["run"]["freshness"]["level"] == "informativo"
    assert status["run"]["freshness"]["age_hours"] == 31.1


def test_a_department_scoped_check_never_becomes_the_latest_national_run(tmp_path):
    root = tmp_path / "runs"

    def run(name, cutoff, identity, scope=None):
        data = {
            "cutoff": cutoff,
            "processes": [
                {
                    "process_reference": f"ref:{identity}",
                    "source": "secop1",
                    "source_identity": identity,
                    "object": "Mobiliario",
                    "excluded_reason": None,
                    "amount": "28480000",
                }
            ],
        }
        if scope:
            data["geography"] = {"scope": scope}
        path = root / name / "processes.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    run("en01-national", "2026-11-29T01:30:00-05:00", "secop1:26-13-1")
    run("en01-casanare", "2026-12-01T10:00:00-05:00", "secop1:26-13-14853913", "departments")
    result = panel.consolidate(root, reviews=[])
    records = {r["key"]: r for r in result["records"]}

    assert result["latest_discovery"]["run"] == "en01-national"
    # The check still contributes a real discovery date for what it found.
    assert records["secop1:26-13-14853913"]["first_seen_at"] == "2026-12-01T10:00-05:00"
    assert records["secop1:26-13-14853913"]["new_in_latest_run"] is False
