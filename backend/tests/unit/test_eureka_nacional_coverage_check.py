"""Offline reading of the Casanare coverage check; synthetic run folders only."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_coverage_check as check
import eureka_nacional_en01 as en01

CASANARE = en01.DEFAULT_GEOGRAPHY.with_name(
    "eureka_nacional_geography_casanare(from_licitaciones_info).v1.json"
)


def row(identity, published, department="Casanare", code=None):
    return {
        "source_identity": identity,
        "published_at": published,
        "department": department,
        "codigo_proceso": code,
        "source": "secop1",
    }


def make(tmp_path, rows, *, status="discovery_completed", errors=(), scope=("Casanare",)):
    run = tmp_path / "en01-casanare"
    run.mkdir()
    (run / "processes.json").write_text(
        json.dumps(
            {
                "geography": {"scope": "departments", "expected_departments": list(scope)},
                "pages": [{"page": 1}],
                "processes": rows,
            }
        ),
        encoding="utf-8",
    )
    (run / "metrics.json").write_text(json.dumps({"status": status, "request_credits_used": 2}))
    (run / "errors.json").write_text(json.dumps(list(errors)))
    return run


AFTER_WEEKEND = [
    row("secop1:26-13-14860001", "2026-12-01T09:30:00"),
    row("secop1:26-13-14855000", "2026-11-30T15:00:00"),
    row("secop1:26-13-14851000", "2026-11-25T10:00:00"),
]


def test_the_casanare_geography_is_derived_from_the_national_capture():
    ids, scope = en01.load_geography(CASANARE)
    national = en01.load_national_locations()

    assert len(ids) == 19
    assert ids == tuple(i for i in national if i[:4] == "4009")
    assert scope["expected_departments"] == ["Casanare"]
    assert len(national) == 1130  # the usual national capture is untouched


def test_positive_when_the_process_is_received(tmp_path):
    run = make(tmp_path, [*AFTER_WEEKEND, row(check.TARGET, "2026-11-28T09:12:00")])
    result = check.evaluate(run)

    assert result["result"] == "positivo"
    assert result["provider_published_at"] == "2026-11-28T09:12:00"


def test_positive_also_by_process_code(tmp_path):
    run = make(
        tmp_path,
        [*AFTER_WEEKEND, row("secop1:26-13-99", "2026-11-28T09:12:00", code="PMSC-MC-No. 03-2026")],
    )
    assert check.evaluate(run)["result"] == "positivo"


def test_negative_only_with_full_coverage(tmp_path):
    result = check.evaluate(make(tmp_path, AFTER_WEEKEND))

    assert result["result"] == "negativo"
    assert result["casanare_rows"] == 3


def test_stale_feed_is_inconclusive(tmp_path):
    rows = [row("a", "2026-11-27T18:25:00"), row("b", "2026-11-25T10:00:00")]
    result = check.evaluate(make(tmp_path, rows))

    assert result["result"] == "inconcluso"
    assert "el feed sigue sin avisos posteriores al viernes 27-11 18:25" in result["reasons"]


def test_pages_not_reaching_the_date_are_inconclusive(tmp_path):
    rows = [row("a", "2026-12-02T10:00:00"), row("b", "2026-11-30T10:00:00")]
    assert (
        "las páginas leídas no llegan al 28-11" in check.evaluate(make(tmp_path, rows))["reasons"]
    )


def test_session_errors_and_wrong_geography_are_inconclusive(tmp_path):
    run = make(tmp_path, AFTER_WEEKEND, status="partial", errors=[{"code": "session_not_ready"}])
    assert check.evaluate(run)["result"] == "inconcluso"
    other = tmp_path / "other"
    other.mkdir()
    rows = [
        row(r["source_identity"], r["published_at"], department="Boyacá") for r in AFTER_WEEKEND
    ]
    result = check.evaluate(make(other, rows, scope=("Boyacá",)))
    assert result["result"] == "inconcluso"
    assert "la corrida no estaba limitada a Casanare" in result["reasons"]
