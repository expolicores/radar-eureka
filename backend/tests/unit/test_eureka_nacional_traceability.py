"""New candidates of the latest run and traceability dates (offline, synthetic runs)."""

import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_api as api
import eureka_nacional_panel as panel
from licitaciones_freshness import BOGOTA

NOW = datetime(2026, 11, 29, 9, tzinfo=BOGOTA)


def notice(number, *, excluded=None, deadline=48):
    identity = f"CO1.NTC.{number}"
    return {
        "process_reference": f"ref:{number}",
        "source": "secop2",
        "source_identity": identity,
        "entity_name": f"Entidad {number}",
        "department": "Boyacá",
        "object": "Suministro de elementos de papelería y útiles de oficina",
        "deadline_at": (NOW + timedelta(hours=deadline)).isoformat() if deadline else None,
        "published_at": "2026-11-27T10:00:00",
        "amount": "5500000",
        "excluded_reason": excluded,
    }


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def discovery(root, name, cutoff, processes):
    write(root / name / "processes.json", {"cutoff": cutoff, "processes": processes})


def build(tmp_path):
    root = tmp_path / "runs"
    discovery(root, "en01-old", "2026-11-26T16:00:00-05:00", [notice(1), notice(2)])
    # A derived run (inventory) has no clock of its own and is not a feed observation.
    write(
        root / "en01-inv_old" / "processes.json",
        {"scope": "inventory_batch", "processes": [notice(1)]},
    )
    discovery(
        root,
        "en01-new",
        "2026-11-29T01:30:50-05:00",
        [
            notice(1),  # rediscovered: keeps its original date
            notice(3),  # new and eligible
            notice(4, excluded="supply_mismatch"),  # new but not a commercial candidate
            notice(5, deadline=None),  # new, eligible, validity unknown
        ],
    )
    return root


def by_key(result):
    return {r["key"]: r for r in result["records"]}


def test_new_candidates_are_new_to_eureka_and_commercially_eligible(tmp_path):
    result = panel.consolidate(build(tmp_path), now=NOW, reviews=[])
    records = by_key(result)

    assert result["latest_discovery"] == {
        "run": "en01-new",
        "started_at": "2026-11-29T01:30-05:00",
        "new_identities": 3,
        "new_candidates": ["CO1.NTC.3", "CO1.NTC.5"],
    }
    assert records["CO1.NTC.3"]["new_in_latest_run"] is True
    assert records["CO1.NTC.5"]["new_in_latest_run"] is True  # stays visible without deadline
    assert records["CO1.NTC.5"]["view"] == "validity_review"
    assert records["CO1.NTC.4"]["new_in_latest_run"] is False
    assert records["CO1.NTC.1"]["new_in_latest_run"] is False


def test_rediscovery_keeps_the_first_date_and_updates_last_seen(tmp_path):
    records = by_key(panel.consolidate(build(tmp_path), now=NOW, reviews=[]))
    first = records["CO1.NTC.1"]

    assert first["first_seen_at"] == "2026-11-26T16:00-05:00"
    assert first["first_seen_run"] == "en01-old"
    assert first["first_seen_basis"] == "corrida_de_descubrimiento"
    assert first["last_seen_at"] == "2026-11-29T01:30-05:00"
    assert first["last_seen_run"] == "en01-new"
    assert records["CO1.NTC.2"]["last_seen_run"] == "en01-old"


def test_review_entry_ledger_is_insert_only_and_history_is_not_invented(tmp_path):
    root = build(tmp_path)
    result = panel.consolidate(root, now=NOW, reviews=[])
    by_key(result)["CO1.NTC.1"]["attention"] = {"reason": "x"}  # already in attention
    panel.write_panel(root, result, clock=NOW)
    ledger_path = root / panel.PANEL_DIR / panel.REVIEW_ENTRIES_FILE
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))

    assert ledger["entries"]["CO1.NTC.1"] == {"entered_at": None, "basis": "anterior_al_registro"}
    assert by_key(result)["CO1.NTC.1"]["review_entered_at"] is None

    later = NOW + timedelta(hours=3)
    again = panel.consolidate(root, now=later, reviews=[])
    by_key(again)["CO1.NTC.1"]["attention"] = {"reason": "x"}
    by_key(again)["CO1.NTC.3"]["attention"] = {"reason": "y"}  # enters attention now
    panel.write_panel(root, again, clock=later)
    third = panel.consolidate(root, now=later + timedelta(days=1), reviews=[])
    by_key(third)["CO1.NTC.3"]["attention"] = {"reason": "y"}
    panel.write_panel(root, third, clock=later + timedelta(days=1))
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))

    assert ledger["entries"]["CO1.NTC.3"] == {
        "entered_at": "2026-11-29T12:00-05:00",
        "basis": "observado",
    }
    assert ledger["entries"]["CO1.NTC.1"]["entered_at"] is None
    assert by_key(third)["CO1.NTC.3"]["review_entered_at"] == "2026-11-29T12:00-05:00"
    assert by_key(third)["CO1.NTC.2"]["review_entered_at"] is None
    assert third["review_entries_since"] == "2026-11-29T09:00-05:00"


def test_api_exposes_the_new_view_with_dates(tmp_path):
    root = build(tmp_path)
    panel.write_panel(root, panel.consolidate(root, now=NOW, reviews=[]), clock=NOW)
    registry = tmp_path / "reviews.json"
    write(registry, {"schema": "eureka-nacional-human-reviews/v1", "purpose": "x", "reviews": []})
    store = api.Store(root, registry)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), api.make_handler(store, []))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/api/nacional"
    try:
        with urllib.request.urlopen(base + "/processes?view=new") as response:  # noqa: S310
            page = json.loads(response.read())
        with urllib.request.urlopen(base + "/summary") as response:  # noqa: S310
            summary = json.loads(response.read())
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert sorted(i["key"] for i in page["items"]) == ["CO1.NTC.3", "CO1.NTC.5"]
    item = page["items"][0]
    assert item["first_seen_at"] == "2026-11-29T01:30-05:00"
    assert item["last_seen_at"] == "2026-11-29T01:30-05:00"
    assert "review_entered_at" in item
    assert summary["views"]["new"] == 2
    assert summary["latest_discovery"]["new_candidates"] == ["CO1.NTC.3", "CO1.NTC.5"]


# ------------------------------------------------------------ order, overlap and human labels


def serve(tmp_path, root, reviews=()):
    registry = tmp_path / "reviews.json"
    write(
        registry,
        {"schema": "eureka-nacional-human-reviews/v1", "purpose": "x", "reviews": list(reviews)},
    )
    store = api.Store(root, registry)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), api.make_handler(store, []))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/api/nacional", registry


def get(base, path):
    with urllib.request.urlopen(base + path) as response:  # noqa: S310 - local test server
        return json.loads(response.read())


def post(base, path, body):
    request = urllib.request.Request(  # noqa: S310 - local test server
        base + path,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "X-Eureka-Nacional": "1"},
    )
    try:
        with urllib.request.urlopen(request) as response:  # noqa: S310
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def uncertain_result(number):
    return {
        "process_reference": f"ref:{number}",
        "status": "not_resolved",
        "review_category": "documentary_silence",
        "documents": [],
    }


def build_with_attention(tmp_path):
    root = build(tmp_path)
    # Process 3 (new in the latest run) and process 2 (older) get an uncertain analysis.
    write(
        root / "en01-new" / "validation_results.json",
        {"results": [uncertain_result(3), uncertain_result(2)]},
    )
    return root


def test_default_order_is_most_recent_first_per_view(tmp_path):
    root = build(tmp_path)
    panel.write_panel(root, panel.consolidate(root, now=NOW, reviews=[]), clock=NOW)
    httpd, base, _ = serve(tmp_path, root)
    try:
        opened = [i["key"] for i in get(base, "/processes?view=open")["items"]]
        by_deadline = [i["key"] for i in get(base, "/processes?view=open&sort=deadline")["items"]]
    finally:
        httpd.shutdown()
        httpd.server_close()

    # Discovered on 29-11 first (3, 4 if visible), then 26-11 (1, 2).
    assert opened.index("CO1.NTC.3") < opened.index("CO1.NTC.1")
    assert opened.index("CO1.NTC.3") < opened.index("CO1.NTC.2")
    assert sorted(by_deadline) == sorted(opened)  # same rows, closing-date option kept


def test_attention_orders_known_entries_first_then_discovery_without_inventing_dates():
    rows = [
        {"key": "a", "review_entered_at": None, "first_seen_at": "2026-11-20T10:00-05:00"},
        {
            "key": "b",
            "review_entered_at": "2026-11-29T09:00-05:00",
            "first_seen_at": "2026-11-01T10:00-05:00",
        },
        {"key": "c", "review_entered_at": None, "first_seen_at": "2026-11-28T10:00-05:00"},
    ]
    rows.sort(key=api.recent_key("attention"))

    assert [r["key"] for r in rows] == ["b", "c", "a"]
    assert rows[1]["review_entered_at"] is None


def test_a_new_process_can_also_require_attention_without_duplicates(tmp_path):
    root = build_with_attention(tmp_path)
    panel.write_panel(root, panel.consolidate(root, now=NOW, reviews=[]), clock=NOW)
    httpd, base, _ = serve(tmp_path, root)
    try:
        new = [i["key"] for i in get(base, "/processes?view=new")["items"]]
        attention = [i["key"] for i in get(base, "/processes?view=attention")["items"]]
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert "CO1.NTC.3" in new
    assert "CO1.NTC.3" in attention
    assert len(new) == len(set(new))
    assert len(attention) == len(set(attention))


def test_label_change_uses_reviews_with_controlled_supersede(tmp_path):
    root = build_with_attention(tmp_path)
    panel.write_panel(root, panel.consolidate(root, now=NOW, reviews=[]), clock=NOW)
    httpd, base, registry = serve(tmp_path, root)
    try:
        before = get(base, "/processes/CO1.NTC.3")
        status, first = post(
            base, "/reviews/CO1.NTC.3", {"experience": "undetermined", "note": "Anexo ilegible"}
        )
        status_conflict, _ = post(base, "/reviews/CO1.NTC.3", {"experience": "no_requirement"})
        status_ok, second = post(
            base,
            "/reviews/CO1.NTC.3",
            {"experience": "no_requirement", "supersede": True, "evidence": ["Invitación p. 2"]},
        )
        attention = [i["key"] for i in get(base, "/processes?view=attention")["items"]]
        new = [i["key"] for i in get(base, "/processes?view=new")["items"]]
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert before["group"] == "uncertain"
    assert status == 201
    assert first["process"]["group"] == "human_undetermined"
    assert status_conflict == 422  # never overwritten silently
    assert status_ok == 201
    after = second["process"]
    assert after["group"] == "human_favorable"
    # The automated result stays separate and unchanged.
    assert after["analysis"]["status"] == before["analysis"]["status"] == "not_resolved"
    assert after["analysis"]["finding"] == "uncertain"
    stored = json.loads(registry.read_text(encoding="utf-8"))["reviews"]
    assert len(stored) == 2
    assert stored[1]["supersedes"] == [stored[0]["review_id"]]
    assert all(r["system_verified"] is False for r in stored)
    # Reviewed: no longer pending in attention, still listed among the new ones.
    assert "CO1.NTC.3" not in attention
    assert "CO1.NTC.3" in new
