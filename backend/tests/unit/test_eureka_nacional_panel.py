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
    assert record(result, "CO1.NTC.3")["view"] == "validity_review"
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


# ---------------------------------------------------------------- validity review and urgency


def test_unknown_validity_has_its_own_view_and_separate_lots(tmp_path):
    make_run(tmp_path, "en01-a", [process(1, deadline=30), process(2, deadline=None)])
    consolidated = build(tmp_path)

    proposal = next_lot.propose(tmp_path, panel=consolidated)

    assert record(consolidated, "CO1.NTC.2")["view"] == "validity_review"
    kinds = {lot["kind"]: lot for lot in proposal["lots"]}
    assert [i["identity"] for i in kinds["secop2_inventory"]["items"]] == ["CO1.NTC.1"]
    unconfirmed = kinds["secop2_inventory_vigencia_por_confirmar"]
    assert [i["identity"] for i in unconfirmed["items"]] == ["CO1.NTC.2"]
    assert unconfirmed["recommended"] is False
    assert unconfirmed["validity"] == "por_confirmar"
    assert proposal["lots"][-1] is unconfirmed  # always after the dated lots


def test_processes_closing_soon_stay_visible_as_urgent(tmp_path):
    make_run(tmp_path, "en01-a", [process(1, deadline=3), process(2, deadline=30)])
    consolidated = build(tmp_path)

    proposal = next_lot.propose(tmp_path, panel=consolidated)

    assert record(consolidated, "CO1.NTC.1")["urgent"] is True
    assert record(consolidated, "CO1.NTC.1")["view"] == "open"
    assert record(consolidated, "CO1.NTC.2")["urgent"] is False
    assert [u["identity"] for u in proposal["urgent_for_human_decision"]] == ["CO1.NTC.1"]
    assert all(i["identity"] != "CO1.NTC.1" for lot in proposal["lots"] for i in lot["items"])


# ---------------------------------------------------------------- findings refresh


def refresh_fixture(
    tmp_path, monkeypatch, *, held=True, stored_complete=False, new_complete=True, waiver=True
):
    import eureka_nacional_findings_recompute as recompute
    import eureka_nacional_findings_refresh as refresh

    stored = {
        "process_reference": f"licitaciones_info:{PROFILE_ID}:1",
        "status": "not_resolved",
        "review_category": "documentary_silence",
        "document_coverage": {"complete_primary": stored_complete},
    }
    documents = [
        {
            "process_reference": f"licitaciones_info:{PROFILE_ID}:1",
            "documents": [governing_doc("10")],
        }
    ]
    make_run(tmp_path, "en01-a", [process(1)], documents=documents, results=[stored])
    receipts = {"10:pdf": ("run", {})} if held else {}
    monkeypatch.setattr(recompute, "held_receipts", lambda root: receipts)
    text = "No se exigen experiencia ni Registro Único de Proponentes." if waiver else "Objeto."

    def extract(inventory, receipts, *, runner, settings):
        from types import SimpleNamespace

        return [
            {
                **inventory[0],
                "complete": new_complete,
                "pages_seen": [1],
                "total_pages": 1,
                "fragments": [
                    SimpleNamespace(
                        text=text,
                        source_locator={"page_number": 1, "extraction_method": "native_pdf_text"},
                    )
                ],
            }
        ]

    monkeypatch.setattr(recompute, "extract_documents", extract)
    consolidated = panel.consolidate(tmp_path, now=NOW, reviews=[], apply_refresh=False)
    return refresh, refresh.refresh(tmp_path, runner=None, settings=None, panel=consolidated)


def test_refresh_applies_current_rules_and_keeps_the_previous_result(tmp_path, monkeypatch):
    refresh, rows = refresh_fixture(tmp_path, monkeypatch)
    path = refresh.write_refresh(tmp_path, rows, now=NOW)

    [row] = rows
    assert row["decision"] == "aplicado"
    assert row["new"]["method"] == "en01-contextual-v6"
    assert row["new"]["review_category"] == "explicit_favorable"
    assert row["previous"]["status"] == "not_resolved"
    refreshed = panel.consolidate(tmp_path, now=NOW, reviews=[])
    only = record(refreshed, "CO1.NTC.1")
    assert only["analysis"]["refresh"]["decision"] == "aplicado"
    assert only["analysis"]["status"] == "no_experience_required"  # single, fully read rector
    assert only["analysis"]["finding"] == "confirmed"
    assert only["analysis_previous"]["finding"] == "uncertain"
    with pytest.raises(FileExistsError):
        refresh.write_refresh(tmp_path, rows, now=NOW)  # a refresh is never overwritten
    assert path.is_file()


def test_refresh_needs_a_held_governing_document(tmp_path, monkeypatch):
    _, rows = refresh_fixture(tmp_path, monkeypatch, held=False)

    assert rows[0]["decision"] == "sin_evidencia_documental_suficiente"
    assert "new" not in rows[0]


def test_refresh_never_replaces_a_more_complete_stored_reading(tmp_path, monkeypatch):
    refresh, rows = refresh_fixture(tmp_path, monkeypatch, stored_complete=True, new_complete=False)
    refresh.write_refresh(tmp_path, rows, now=NOW)

    assert rows[0]["decision"] == "conservado_previo_menor_cobertura"
    kept = record(panel.consolidate(tmp_path, now=NOW, reviews=[]), "CO1.NTC.1")
    assert kept["analysis"]["file"] == "en01-a/validation_results.json"
    assert kept["analysis"]["refresh"]["decision"] == "conservado_previo_menor_cobertura"


def test_document_lot_prefers_the_named_governing_document_over_a_hinted_one(tmp_path):
    hinted = {
        **governing_doc("11"),
        "name": "Convocatoria a veedurías",
        "role": "unknown",
        "role_hint": "primary",
    }
    documents = [
        {
            "process_reference": f"licitaciones_info:{PROFILE_ID}:1",
            "documents": [hinted, governing_doc("12")],
        }
    ]
    make_run(tmp_path, "en01-a", [process(1)], documents=documents)

    proposal = next_lot.propose(tmp_path, panel=build(tmp_path))

    lot = next(lot for lot in proposal["lots"] if lot["kind"] == "secop2_documents")
    assert [i["document_id"] for i in lot["items"]] == ["12"]


# ---------------------------------------------------------------- attention view


def attention_run(tmp_path, *, status="not_resolved", review="documentary_silence", seen=None):
    doc = governing_doc("10")
    analysed = {**doc, "total_pages": 11, "pending_pages": [3, 5] if seen is None else []}
    analysis = {
        "process_reference": f"licitaciones_info:{PROFILE_ID}:1",
        "status": status,
        "review_category": review,
        "documents": [analysed],
        "evidence": [
            {
                "assertion_type": "NORMATIVA_CONDICIONAL",
                "role": "primary",
                "page": 10,
                "excerpt": "Formato de Experiencia",
            }
        ],
    }
    documents = [
        {
            "process_reference": f"licitaciones_info:{PROFILE_ID}:1",
            "documents": [
                doc,
                {**governing_doc("11"), "name": "Anexo 01 requisitos", "role": "support"},
            ],
        }
    ]
    make_run(tmp_path, "en01-a", [process(1)], documents=documents, results=[analysis])
    write(tmp_path / "en01-a" / "download_receipts.json", {"10:pdf": {"sha256": "x"}})


def test_uncertain_partial_reading_needs_attention_with_clause_and_missing_documents(tmp_path):
    attention_run(tmp_path)

    only = record(build(tmp_path), "CO1.NTC.1")

    focus = only["attention"]
    assert focus["signal"] == "Incertidumbre"
    assert focus["coverage"] == [
        {
            "document": "Invitación pública",
            "seen": 9,
            "total": 11,
            "pending_pages": [3, 5],  # which pages are missing is recorded
            "stop_reason": None,
        }
    ]
    assert "9 de 11 páginas" in focus["reason"]
    assert focus["missing_documents"] == ["Anexo 01 requisitos"]
    assert focus["clauses"] == [
        {"page": 10, "text": "Formato de Experiencia", "kind": "condicional"}
    ]


def test_focused_ocr_clause_is_shown_without_changing_the_classification(tmp_path):
    attention_run(tmp_path)
    write(
        tmp_path / "en01-a" / "focused_ocr_10_p3_5_t6.json",
        {
            "document_id": "10",
            "pages": {
                "5": {
                    "experience_assertions": [
                        {
                            "type": "EXIGENCIA",
                            "basis": "explicit_bidder_requirement",
                            "clause": "requisitos habilitantes de capacidad de experiencia",
                        }
                    ]
                }
            },
        },
    )

    only = record(build(tmp_path), "CO1.NTC.1")

    assert only["group"] == "uncertain"
    assert only["analysis"]["status"] == "not_resolved"
    assert only["attention"]["clauses"][0]["kind"] == "ocr_focalizado"
    assert only["attention"]["clauses"][0]["page"] == 5
    assert "OCR focalizado" in only["attention"]["reason"]


def test_reviewed_or_required_processes_do_not_ask_for_attention(tmp_path):
    attention_run(tmp_path, status="experience_required", review="explicit_requirement")
    required = record(build(tmp_path), "CO1.NTC.1")
    reviewed = record(
        build(tmp_path, [{"identifiers": ["CO1.NTC.1"], "commercial_assessment": "pending"}]),
        "CO1.NTC.1",
    )

    assert required["attention"] is None
    assert reviewed["attention"] is None
    assert reviewed["view"] == "open"  # still visible


def test_a_later_documentary_analysis_supersedes_an_older_refresh(tmp_path, monkeypatch):
    import os

    refresh, rows = refresh_fixture(tmp_path, monkeypatch)
    path = refresh.write_refresh(tmp_path, rows, now=NOW)
    later = {
        "process_reference": f"licitaciones_info:{PROFILE_ID}:1",
        "status": "experience_required",
        "review_category": "explicit_requirement",
        "document_coverage": {"complete_primary": True},
    }
    target = tmp_path / "en01-target_a_asym1" / "validation_results.json"
    write(target, {"results": [later]})
    stamp = path.stat().st_mtime
    os.utime(target, (stamp + 60, stamp + 60))

    only = record(panel.consolidate(tmp_path, now=NOW, reviews=[]), "CO1.NTC.1")
    assert only["analysis"]["status"] == "experience_required"
    assert only["analysis"]["file"] == "en01-target_a_asym1/validation_results.json"
    assert only["analysis"]["refresh"]["decision"] == "superado_por_analisis_posterior"
    assert "analysis_previous" not in only

    os.utime(target, (stamp - 60, stamp - 60))  # an older analysis still yields to the refresh
    only = record(panel.consolidate(tmp_path, now=NOW, reviews=[]), "CO1.NTC.1")
    assert only["analysis"]["refresh"]["decision"] == "aplicado"
