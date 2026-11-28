"""Offline tests for the national panel, the human review command and the next-lot generator.

Synthetic stored runs reproduce the shape of real artifacts (processes, inventories,
receipts, attempts, analyses). No network, no browser and no run directory is created by
the generator."""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_inventory_batch as inventory_batch
import eureka_nacional_next_lot as next_lot
import eureka_nacional_panel as panel
import eureka_nacional_reviews as reviews
from licitaciones_freshness import BOGOTA

NOW = datetime(2026, 11, 28, 10, tzinfo=BOGOTA)
PROFILE_ID = "7654321"
MIB = 1024 * 1024


def at(hours):
    return (NOW + timedelta(hours=hours)).isoformat()


def process(number, *, identity=None, source="secop2", deadline=48, obj=None, **extra):
    identity = identity or f"CO1.NTC.{number}"
    return {
        "process_reference": f"licitaciones_info:{PROFILE_ID}:{number}",
        "source": source,
        "source_identity": identity,
        "entity_name": f"Entidad {number}",
        "department": "Boyacá",
        "object": obj or "Suministro de elementos de papelería y útiles de oficina",
        "deadline_at": at(deadline) if deadline is not None else None,
        "published_at": at(-24),
        "amount": "5500000",
        "sampled": False,
        "excluded_reason": None,
        "inventory_capable": source == "secop2",
        "inventory_keys": {"idContrato": number, "id_fuente_contract": 3, "idUltimaFase": identity},
        "source_url": f"https://community.secop.gov.co/Public/?noticeUID={identity}"
        if source == "secop2"
        else None,
        **extra,
    }


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def make_run(root, name, processes, *, documents=None, results=None, window=True):
    run = root / name
    write(run / "processes.json", {"cutoff": NOW.isoformat(), "processes": processes})
    if documents is not None:
        write(run / "documents.json", documents)
    if results is not None:
        write(run / "validation_results.json", {"results": results})
    if window:
        rows = [
            {
                "source_identity": p["source_identity"],
                "source": p["source"],
                "excluded_reason": p["excluded_reason"],
                "commercial_priority": "A",
                "validity_status": "open",
            }
            for p in processes
        ]
        write(run / "window_reevaluation_2d.json", {"rows": rows})
    return run


def governing_doc(document_id, **extra):
    return {
        "document_id": document_id,
        "name": "Invitación pública",
        "role": "primary",
        "extension": "pdf",
        "url": "https://community.secop.gov.co/Public/Archive/RetrieveFile/Index?DocumentId="
        + document_id,
        **extra,
    }


def build(root, registry=()):
    return panel.consolidate(root, now=NOW, reviews=list(registry))


def record(result, key):
    return next(r for r in result["records"] if r["key"] == key)


# ---------------------------------------------------------------- panel


def test_same_identity_in_several_runs_is_one_record(tmp_path):
    make_run(tmp_path, "en01-a", [process(1, entity_name="Antes")])
    make_run(tmp_path, "en01-b", [process(1, entity_name="Después", sampled=True)])

    result = build(tmp_path)

    assert [r["key"] for r in result["records"]] == ["CO1.NTC.1"]
    only = result["records"][0]
    assert [x["run"] for x in only["runs"]] == ["en01-a", "en01-b"]
    assert only["selected"] is True
    assert only["entity_name"] == "Después"


def test_panel_never_carries_the_profile_identifier(tmp_path):
    other = process(
        9, identity=f"licitaciones_info:{PROFILE_ID}:9", source="otro_portal", id_contrato="9"
    )
    make_run(tmp_path, "en01-a", [process(1), other])

    result = build(tmp_path)

    assert PROFILE_ID not in json.dumps(result)
    assert {r["key"] for r in result["records"]} == {"CO1.NTC.1", "otro_portal:9"}


def test_expired_processes_go_to_history_and_unknown_stays_visible(tmp_path):
    make_run(
        tmp_path,
        "en01-a",
        [process(1, deadline=-1), process(2, deadline=30), process(3, deadline=None)],
    )

    result = build(tmp_path)

    assert record(result, "CO1.NTC.1")["view"] == "history"
    assert record(result, "CO1.NTC.2")["view"] == "open"
    assert record(result, "CO1.NTC.3")["validity"] == "unknown"
    assert record(result, "CO1.NTC.3")["view"] == "open"
    assert [r["key"] for r in result["records"]][:2] == ["CO1.NTC.2", "CO1.NTC.3"]


def test_favorable_human_review_stands_out_without_touching_the_formal_status(tmp_path):
    analysis = {
        "process_reference": f"licitaciones_info:{PROFILE_ID}:1",
        "status": "not_resolved",
        "review_category": "documentary_silence",
    }
    make_run(tmp_path, "en01-a", [process(1), process(2)], results=[analysis])
    registry = [
        {
            "identifiers": ["CO1.NTC.1"],
            "observation": "no_experience_requirement_found",
            "mpne_observation": {"label": "positive_control_candidate"},
            "system_verified": False,
        }
    ]

    result = build(tmp_path, registry)

    favorable = record(result, "CO1.NTC.1")
    assert favorable["group"] == "human_favorable"
    assert favorable["analysis"]["status"] == "not_resolved"
    assert favorable["analysis"]["finding"] == "uncertain"
    assert favorable["mpne_control"] is True
    assert result["records"][0]["key"] == "CO1.NTC.1"


def test_commercial_exclusions_are_kept_in_their_own_view(tmp_path):
    make_run(tmp_path, "en01-a", [process(1, obj="Servicio de aseo y cafetería")])

    result = build(tmp_path)

    assert record(result, "CO1.NTC.1")["view"] == "excluded"


def test_document_states_size_blocked_pending_and_analyzed(tmp_path):
    big = governing_doc("10", displayed_size_bytes=14 * MIB)
    documents = [
        {"process_reference": f"licitaciones_info:{PROFILE_ID}:1", "documents": [big]},
        {
            "process_reference": f"licitaciones_info:{PROFILE_ID}:2",
            "documents": [governing_doc("20")],
        },
        {
            "process_reference": f"licitaciones_info:{PROFILE_ID}:3",
            "documents": [governing_doc("30")],
            "inventory_complete": False,
        },
    ]
    make_run(tmp_path, "en01-a", [process(1), process(2), process(3)], documents=documents)

    result = build(tmp_path)

    assert record(result, "CO1.NTC.1")["documents_status"] == "bloqueado_por_tamano"
    assert record(result, "CO1.NTC.2")["documents_status"] == "rector_pendiente"
    assert record(result, "CO1.NTC.3")["documents_status"] == "inventario_incompleto"
    assert record(result, "CO1.NTC.1")["url"].startswith("https://community.secop.gov.co/")


def test_panel_build_is_idempotent(tmp_path):
    make_run(tmp_path, "en01-a", [process(1), process(2, deadline=-5)])

    first = panel.write_panel(tmp_path, build(tmp_path))
    html_one = (first / "panel.html").read_bytes()
    panel.write_panel(tmp_path, build(tmp_path))

    assert (first / "panel.html").read_bytes() == html_one
    assert b"</script><script" not in html_one.replace(b"<\\/", b"")
    assert b"http://" not in html_one


# ---------------------------------------------------------------- human reviews


def registry():
    return {
        "schema": "eureka-nacional-human-reviews/v1",
        "purpose": "x",
        "reviews": [
            {
                "identifiers": ["CO1.NTC.5"],
                "observation": "no_experience_requirement_found",
                "system_verified": False,
            }
        ],
    }


def test_review_is_appended_with_both_aspects_and_never_verified_by_system():
    data = registry()

    entry = reviews.add_review(
        data,
        "26-13-123456",
        experience="requirement",
        commercial="not_interesting",
        note="p. 21",
        now=NOW,
    )

    assert entry["identifiers"] == ["secop1:26-13-123456", "26-13-123456"]
    assert entry["observation"] == "experience_requirement_found"
    assert entry["commercial_assessment"] == "not_interesting"
    assert entry["system_verified"] is False
    assert data["reviews"][0]["review_id"] == "legacy:0"
    assert len(data["reviews"]) == 2


def test_contradicting_review_needs_supersede_and_keeps_history():
    data = registry()

    with pytest.raises(reviews.ReviewError, match="supersede"):
        reviews.add_review(data, "CO1.NTC.5", experience="requirement", now=NOW)
    entry = reviews.add_review(data, "CO1.NTC.5", experience="requirement", supersede=True, now=NOW)

    assert entry["supersedes"] == ["legacy:0"]
    assert len(data["reviews"]) == 2
    latest = panel.latest_human(data["reviews"])
    assert latest["experience"] == "experience_requirement_found"
    assert latest["count"] == 2


def test_commercial_assessment_alone_does_not_conflict_with_experience():
    data = registry()

    reviews.add_review(data, "CO1.NTC.5", commercial="interesting", now=NOW)

    latest = panel.latest_human(data["reviews"])
    assert latest == {
        "experience": "no_experience_requirement_found",
        "commercial": "interesting",
        "reviewed": True,
        "count": 2,
    }


def test_exact_repeat_is_not_duplicated():
    data = registry()
    reviews.add_review(data, "CO1.NTC.5", commercial="pending", note="ver", now=NOW)

    with pytest.raises(reviews.ReviewError, match="ya esta registrada"):
        reviews.add_review(data, "CO1.NTC.5", commercial="pending", note="ver", now=NOW)


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"identity": "1234"}, "Identidad"),
        ({"identity": "CO1.NTC.5", "experience": None, "commercial": None}, "al menos"),
        ({"identity": "CO1.NTC.5", "reviewed_on": "28/11/2026"}, "Fecha"),
        ({"identity": "CO1.NTC.5", "note": f"licitaciones_info:{PROFILE_ID}:5"}, "proveedor"),
        ({"identity": "CO1.NTC.5", "note": f"perfil {PROFILE_ID}"}, "proveedor"),
    ],
)
def test_invalid_reviews_are_refused(kwargs, match):
    arguments = {"commercial": "pending", **kwargs}
    identity = arguments.pop("identity")

    with pytest.raises(reviews.ReviewError, match=match):
        reviews.add_review(registry(), identity, forbidden=[PROFILE_ID], now=NOW, **arguments)


def test_review_cli_writes_the_registry_atomically(tmp_path, monkeypatch, capsys):
    import eureka_nacional_en01 as runner

    make_run(tmp_path / "runs", "en01-a", [process(5)])
    monkeypatch.setattr(runner, "OUTPUT_ROOT", tmp_path / "runs")
    path = tmp_path / "reviews.json"
    write(path, registry())

    code = reviews.main(
        [
            "--file",
            str(path),
            "add",
            "CO1.NTC.5",
            "--commercial",
            "interesting",
            "--date",
            "2026-11-28",
        ]
    )
    unknown = reviews.main(["--file", str(path), "add", "CO1.NTC.999", "--commercial", "pending"])

    assert code == 0
    assert unknown == 1
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["reviews"][0]["review_id"] == "legacy:0"
    assert stored["reviews"][1]["commercial_assessment"] == "interesting"
    assert "no figura" in capsys.readouterr().out


# ---------------------------------------------------------------- next lot


def lot_root(tmp_path):
    processes = [
        process(1, deadline=72),
        process(2, deadline=30),
        process(3, deadline=-2),  # closed
        process(4, deadline=3),  # closing too soon
        process(5, deadline=40),  # reviewed by the operator
        process(6, deadline=50, obj="Servicio de aseo"),  # commercially excluded
        process(7, deadline=45),  # already inventoried, governing pending
        process(8, deadline=46),  # inventoried, governing already attempted
        process(9, deadline=47),  # inventoried, governing too large
    ]
    documents = [
        {
            "process_reference": f"licitaciones_info:{PROFILE_ID}:7",
            "documents": [governing_doc("70")],
        },
        {
            "process_reference": f"licitaciones_info:{PROFILE_ID}:8",
            "documents": [governing_doc("80")],
        },
        {
            "process_reference": f"licitaciones_info:{PROFILE_ID}:9",
            "documents": [governing_doc("90", displayed_size_bytes=17 * MIB)],
        },
    ]
    make_run(tmp_path, "en01-a", processes, documents=documents)
    write(
        tmp_path / "en01-target_x" / "targeted_attempts" / "a.json",
        {"document_id": "80", "outcome": "rejected", "reason": "http_error"},
    )
    registry_ = [
        {
            "identifiers": ["CO1.NTC.5"],
            "observation": "experience_requirement_found",
            "system_verified": False,
        }
    ]
    return build(tmp_path, registry_)


def test_next_lot_proposes_only_eligible_open_processes_in_closing_order(tmp_path):
    consolidated = lot_root(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())

    proposal = next_lot.propose(tmp_path, panel=consolidated)

    assert sorted(p.name for p in tmp_path.iterdir()) == before  # nothing created
    inventory = next(lot for lot in proposal["lots"] if lot["kind"] == "secop2_inventory")
    assert [i["identity"] for i in inventory["items"]] == ["CO1.NTC.2", "CO1.NTC.1"]
    expected = inventory_batch.build_plan(
        tmp_path,
        "en01-a",
        2,
        ["CO1.NTC.2", "CO1.NTC.1"],
        credit_limit=next_lot.SECOP2_INVENTORY_CREDITS,
        duration_seconds=next_lot.SECOP2_INVENTORY_SECONDS,
    )
    assert inventory["batch_sha256"] == expected["batch_sha256"]
    assert inventory["limits"]["credit_limit"] <= 30
    assert inventory["limits"]["downloads"] == 0
    reasons = {x["identity"]: x["reason"] for x in proposal["not_proposed"]}
    assert reasons["CO1.NTC.4"] == "cierre_inminente"
    assert reasons["CO1.NTC.5"] == "ya_revisado_por_el_titular"
    assert reasons["CO1.NTC.8"] == "intento_ya_consumido"
    assert reasons["CO1.NTC.9"] == "bloqueado_por_tamano"
    assert "CO1.NTC.3" not in reasons  # history is not a candidate, but stays in the panel


def test_next_lot_documents_skip_held_and_attempted_and_list_size_blocked(tmp_path):
    proposal = next_lot.propose(tmp_path, panel=lot_root(tmp_path))

    documents = next(lot for lot in proposal["lots"] if lot["kind"] == "secop2_documents")
    assert [i["document_id"] for i in documents["items"]] == ["70"]
    assert documents["limits"]["max_bytes_per_document"] == 10 * MIB
    assert documents["budget"]["licitaciones_credits"] == 0
    assert [x["identity"] for x in proposal["size_blocked_for_human_review"]] == ["CO1.NTC.9"]


def test_next_lot_is_idempotent_and_respects_the_lot_size(tmp_path):
    processes = [process(n, deadline=20 + n) for n in range(1, 13)]
    make_run(tmp_path, "en01-a", processes)
    consolidated = build(tmp_path)

    first = next_lot.propose(tmp_path, panel=consolidated)
    second = next_lot.propose(tmp_path, panel=consolidated)

    [lot] = first["lots"]
    assert len(lot["items"]) == next_lot.SECOP2_INVENTORY_MAX
    assert len(lot["deferred"]) == 12 - next_lot.SECOP2_INVENTORY_MAX
    assert lot["recommended"] is True
    assert first == second


def test_required_experience_is_never_proposed_but_stays_in_the_panel(tmp_path):
    analysis = {
        "process_reference": f"licitaciones_info:{PROFILE_ID}:1",
        "status": "experience_required",
        "review_category": "explicit_requirement",
    }
    make_run(tmp_path, "en01-a", [process(1), process(2)], results=[analysis])
    consolidated = build(tmp_path)

    proposal = next_lot.propose(tmp_path, panel=consolidated)

    assert record(consolidated, "CO1.NTC.1")["group"] == "experience_required"
    assert {x["identity"]: x["reason"] for x in proposal["not_proposed"]}["CO1.NTC.1"] == (
        "experiencia_exigida"
    )
