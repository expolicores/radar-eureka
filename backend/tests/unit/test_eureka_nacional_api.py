"""Offline tests for the national tab API: local files only, no provider requests."""

import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_api as api
import eureka_nacional_panel as panel
from licitaciones_freshness import BOGOTA

NOW = datetime(2026, 11, 28, 22, tzinfo=BOGOTA)
RFI = "Solicitud de información a los Proveedores (SECOPII)"


def process(number, *, deadline=30, obj="Adquisición de papelería y útiles de oficina", **extra):
    identity = f"CO1.NTC.{number}"
    return {
        "process_reference": f"ref:{number}",
        "source": "secop2",
        "source_identity": identity,
        "entity_name": f"Entidad {number}",
        "department": "Boyacá",
        "object": obj,
        "amount": str(1000000 * number),
        "modality": "Contratación mínima cuantía",
        "deadline_at": (NOW + timedelta(hours=deadline)).isoformat() if deadline else None,
        "published_at": "2026-11-27T10:00:00",
        "excluded_reason": None,
        "source_url": f"https://community.secop.gov.co/Public/?noticeUID={identity}",
        **extra,
    }


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def server(tmp_path):
    root = tmp_path / "runs"
    write(root / "en01-a" / "processes.json", {"processes": [process(1), process(2)]})
    write(
        root / "en01-b" / "processes.json",
        {
            "processes": [
                process(1, entity_name="Entidad 1 (actualizada)"),
                process(3, deadline=-5),
                process(4, modality=RFI),
                process(5, provider_status="Canceled"),
            ]
        },
    )
    write(
        root / "en01-b" / "validation_results.json",
        {
            "results": [
                {
                    "process_reference": "ref:2",
                    "status": "not_resolved",
                    "review_category": "documentary_silence",
                    "documents": [],
                },
            ]
        },
    )
    registry_path = tmp_path / "reviews.json"
    write(
        registry_path,
        {
            "schema": "eureka-nacional-human-reviews/v1",
            "purpose": "x",
            "reviews": [
                {
                    "identifiers": ["CO1.NTC.1"],
                    "observation": "no_experience_requirement_found",
                    "system_verified": False,
                }
            ],
        },
    )
    consolidated = panel.consolidate(root, now=NOW, reviews=[])
    panel.write_panel(root, consolidated)
    store = api.Store(root, registry_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), api.make_handler(store, ["7654321"]))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/api/nacional", registry_path
    httpd.shutdown()
    httpd.server_close()


def get(base, path):
    with urllib.request.urlopen(base + path) as response:  # noqa: S310 - local test server
        return json.loads(response.read())


def post(base, path, body, *, header=True):
    request = urllib.request.Request(  # noqa: S310 - local test server
        base + path,
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Content-Type": "application/json",
            **({"X-Eureka-Nacional": "1"} if header else {}),
        },
    )
    try:
        with urllib.request.urlopen(request) as response:  # noqa: S310 - local test server
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_processes_are_deduplicated_and_views_kept_apart(server):
    base, _ = server

    opened = get(base, "/processes?view=open")
    history = get(base, "/processes?view=history")
    excluded = get(base, "/processes?view=excluded")

    keys = [i["key"] for i in opened["items"]]
    assert keys.count("CO1.NTC.1") == 1  # seen in two runs, shown once
    assert {i["key"] for i in history["items"]} == {"CO1.NTC.3", "CO1.NTC.5"}  # closed, cancelled
    assert [i["key"] for i in excluded["items"]] == ["CO1.NTC.4"]  # preparatory (RFI)
    assert excluded["items"][0]["procedure"]["nature"] == "preparatory"
    one = next(i for i in opened["items"] if i["key"] == "CO1.NTC.1")
    assert one["entity_name"] == "Entidad 1 (actualizada)"


def test_favorable_human_review_comes_first_without_changing_formal_status(server):
    base, _ = server

    items = get(base, "/processes?view=open")["items"]

    assert items[0]["key"] == "CO1.NTC.1"
    assert items[0]["group"] == "human_favorable"
    uncertain = next(i for i in items if i["key"] == "CO1.NTC.2")
    assert uncertain["group"] == "uncertain"
    assert uncertain["formal_status"] == "not_resolved"
    assert uncertain["attention"] is not None  # visible and asking for review


def test_filters_sorting_and_pagination(server):
    base, _ = server

    by_amount = get(base, "/processes?view=open&sort=amount_desc")["items"]
    searched = get(base, "/processes?view=open&q=entidad%202")
    paged = get(base, "/processes?view=open&page_size=1&page=2")

    assert [i["key"] for i in by_amount] == ["CO1.NTC.2", "CO1.NTC.1"]
    assert [i["key"] for i in searched["items"]] == ["CO1.NTC.2"]
    assert paged["total"] == 2
    assert len(paged["items"]) == 1


def test_summary_and_detail(server):
    base, _ = server

    summary = get(base, "/summary")
    detail = get(base, "/processes/CO1.NTC.1")

    assert summary["network_requests"] == 0
    assert summary["views"]["open"] == 2
    assert detail["human_reviews"][0]["observation"] == "no_experience_requirement_found"
    with pytest.raises(urllib.error.HTTPError):
        get(base, "/processes/CO1.NTC.999")


def test_review_registration_updates_the_view_and_keeps_history(server):
    base, registry_path = server

    status, result = post(
        base, "/reviews/CO1.NTC.2", {"experience": "requirement", "note": "Invitación p. 5"}
    )

    assert status == 201
    assert result["process"]["group"] == "human_requirement"
    assert result["process"]["attention"] is None
    stored = json.loads(registry_path.read_text(encoding="utf-8"))
    assert stored["reviews"][-1]["identifiers"] == ["CO1.NTC.2"]
    assert stored["reviews"][-1]["system_verified"] is False
    status, error = post(base, "/reviews/CO1.NTC.2", {"experience": "no_requirement"})
    assert status == 422
    assert "supersede" in error["detail"]


@pytest.mark.parametrize(
    ("path", "body", "header", "status"),
    [
        ("/reviews/CO1.NTC.2", {"commercial": "pending"}, False, 403),  # cross-site guard
        ("/reviews/CO1.NTC.999", {"commercial": "pending"}, True, 422),  # unknown process
        ("/reviews/CO1.NTC.2", {"commercial": "pending", "note": "perfil 7654321"}, True, 422),
        ("/reviews/CO1.NTC.2", {}, True, 422),
    ],
)
def test_invalid_review_requests_are_refused(server, path, body, header, status):
    base, _ = server

    assert post(base, path, body, header=header)[0] == status


def test_the_api_module_has_no_provider_client():
    source = Path(api.__file__).read_text(encoding="utf-8")

    assert "playwright" not in source
    assert "licitaciones.info" not in source.replace("Licitaciones.info", "")
    assert "urllib.request" not in source


def pending_record(key, view="open", **data):
    return {
        "key": key,
        "view": view,
        "group": "not_analyzed",
        "documents_status": "sin_inventario",
        "first_seen_at": "2026-11-27T04:59:59Z",
        "first_seen_basis": "corrida_de_descubrimiento",
        "last_seen_at": "2026-11-29T10:00:00-05:00",
        "human": {"reviewed": False},
        **data,
    }


@pytest.mark.parametrize(
    ("fields", "hidden"),
    [
        ({}, True),  # 26 de noviembre, 23:59:59 en Bogot\u00e1, redescubierto el 29.
        ({"first_seen_at": "2026-11-27T05:00:00Z", "new_in_latest_run": True}, False),
        ({"first_seen_at": None}, False),
        ({"first_seen_at": "2026-11-24"}, False),
        ({"first_seen_basis": "fecha_de_archivo"}, False),
        ({"human": {"reviewed": True}}, False),
        ({"human_reviews": [{"observation": "undetermined"}]}, False),
        ({"analysis": {"status": "not_resolved"}}, False),
        ({"analysis_history": [{"status": "not_resolved"}]}, False),
        ({"documents_status": "analizado_parcial"}, False),
        ({"group": "uncertain"}, False),
    ],
)
def test_old_document_pending_is_hidden_only_when_all_conditions_match(fields, hidden):
    record = pending_record("process", **fields)
    assert api.hide_old_document_pending(record, "open", True) is hidden
    assert not api.hide_old_document_pending(record, "open", False)


def test_old_document_filter_applies_before_pagination_and_preserves_other_views():
    records = [
        pending_record("old-open"),
        pending_record("old-unknown", "validity_review"),
        pending_record("old-history", "history"),
        pending_record("old-excluded", "excluded"),
        pending_record("reviewed", human={"reviewed": True}, attention={"signal": "test"}),
        pending_record("new", first_seen_at="2026-11-29T10:00-05:00", new_in_latest_run=True),
    ]
    original = json.dumps(records)
    store = SimpleNamespace(load=lambda: {"records": records}, refreshing=False)
    enabled = {"hide_old_document_pending": "true"}
    before = api.summary(store)
    after = api.summary(store, hide_old_pending=True)

    assert before["records"] == after["records"] == 6
    assert before["views"] == {
        "open": 3,
        "validity_review": 1,
        "history": 1,
        "excluded": 1,
        "attention": 1,
        "new": 1,
    }
    assert after["views"] == {**before["views"], "open": 2, "validity_review": 0}
    page = api.list_processes(store, {**enabled, "view": "open", "page_size": "1", "page": "2"})
    assert page["total"] == 2
    assert [item["key"] for item in page["items"]] == ["reviewed"]
    assert api.list_processes(store, {"view": "open"})["total"] == 3
    for view, key in [
        ("new", "new"),
        ("attention", "reviewed"),
        ("history", "old-history"),
        ("excluded", "old-excluded"),
    ]:
        assert [
            r["key"] for r in api.list_processes(store, {**enabled, "view": view})["items"]
        ] == [key]
    assert json.dumps(records) == original
