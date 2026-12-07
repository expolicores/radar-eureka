"""Local read API for the «UCa Nacional sin experiencia» tab (127.0.0.1 only, stdlib).

Serves the consolidated national panel (``panel/panel.json``) and the human review
registry. It never queries Licitaciones.info, SECOP or any other network service, never
downloads documents and never starts discovery, inventories or acquisitions: opening the
tab, filtering or reading a detail only reads local files. The only writes are:

- ``POST /api/nacional/reviews/<identity>``: appends a human review through
  ``eureka_nacional_reviews.add_review`` (same validation as the command line);
- ``POST /api/nacional/refresh``: rebuilds the panel offline from the stored runs.

Classification, findings and MPNE are not recomputed here; the panel's stored results are
shown as they are, with the latest human reviews applied on top.
"""

import argparse
import json
import re
import threading
from datetime import date, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import eureka_nacional_panel as panel_module
import eureka_nacional_reviews as reviews_module
from eureka_nacional_findings import HUMAN_REVIEWS_FILE
from eureka_nacional_ui_documents import DocumentFlow
from eureka_nacional_ui_run import RunController
from eureka_nacional_ui_secop1 import Secop1Assist
from licitaciones_freshness import BOGOTA

PREFIX = "/api/nacional"
PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
CSRF_HEADER = "X-Eureka-Nacional"
MANUAL_UPLOAD_MAX = 16 * 1024 * 1024  # governing PDF attached by the operator
VIEWS = ("new", "attention", "open", "validity_review", "history", "excluded")
OLD_DOCUMENT_PENDING_CUTOFF = date(2026, 11, 26)
OPERATIONAL_DOCUMENT_VIEWS = {"open", "validity_review"}
SORTS = ("recent", "priority", "deadline", "amount_desc", "amount_asc", "published_desc")
LIST_FIELDS = (
    "key",
    "source",
    "entity_name",
    "department",
    "municipality",
    "object",
    "amount",
    "modality",
    "deadline_at",
    "published_at",
    "validity",
    "view",
    "group",
    "urgent",
    "documents_status",
    "url",
    "mpne_control",
    "selected",
    "origin",
    "first_seen_at",
    "first_seen_basis",
    "last_seen_at",
    "review_entered_at",
    "review_entry_basis",
    "new_in_latest_run",
    "budget",
    "exclusion_reasons",
    "pending_reason",
)


class Store:
    """Panel snapshot with the registry's latest human reviews applied (thread safe)."""

    def __init__(self, root, registry_path=HUMAN_REVIEWS_FILE):
        self.root = Path(root)
        self.registry_path = Path(registry_path)
        self.lock = threading.Lock()
        self.refreshing = False
        self._signature = None
        self.panel = {"records": [], "generated_for": None, "runs": 0}
        self.index = {}

    @property
    def panel_path(self):
        return self.root / panel_module.PANEL_DIR / "panel.json"

    def load(self):
        signature = tuple(
            path.stat().st_mtime_ns if path.exists() else None
            for path in (self.panel_path, self.registry_path)
        )
        with self.lock:
            if signature == self._signature:
                return self.panel
            panel = panel_module.read_json(self.panel_path, {"records": []}) or {"records": []}
            registry = reviews_module.load_registry(self.registry_path)
            apply_reviews(panel["records"], registry["reviews"])
            self.panel, self._signature = panel, signature
            self.index = {record["key"]: record for record in panel["records"]}
            return panel

    def record(self, key):
        self.load()
        return self.index.get(key)


def apply_reviews(records, reviews):
    """Latest human reviews on top of the stored panel; formal status and findings unchanged."""
    for record in records:
        own = [
            r
            for r in reviews
            if panel_module.review_keys(record["key"]) & set(map(str, r.get("identifiers", [])))
        ]
        record["human_reviews"] = own
        record["human"] = panel_module.latest_human(own)
        record["group"] = panel_module.visible_group(record)
        record["mpne_control"] = any(r.get("mpne_observation") for r in own)
        if record.get("documents") is not None and "view" in record:
            record["attention"] = panel_module.attention(record)


def hide_old_document_pending(record, view, enabled):
    """A read-only view filter. Approximate discovery dates and any analysis stay visible."""
    if (
        not enabled
        or view not in OPERATIONAL_DOCUMENT_VIEWS
        or record.get("group") != "not_analyzed"
        or record.get("first_seen_basis") != "corrida_de_descubrimiento"
        or (record.get("human") or {}).get("reviewed")
        or record.get("human_reviews")
        or record.get("analysis")
        or record.get("analysis_previous")
        or record.get("analysis_history")
        or record.get("documents_status") in {"analizado", "analizado_parcial"}
    ):
        return False
    try:
        discovered = datetime.fromisoformat(record.get("first_seen_at") or "")
    except (ValueError, TypeError):
        return False
    return discovered.tzinfo is not None and (
        discovered.astimezone(BOGOTA).date() <= OLD_DOCUMENT_PENDING_CUTOFF
    )


def matches(record, params):
    view = params.get("view", "attention")
    if view == "attention":
        if not record.get("attention"):
            return False
    elif view == "new":
        # New to Eureka in the latest discovery run, whatever its validity or analysis state.
        if not record.get("new_in_latest_run"):
            return False
    elif record.get("view") != view:
        return False
    if hide_old_document_pending(record, view, params.get("hide_old_document_pending") == "true"):
        return False
    text = params.get("q", "").strip().lower()
    if (
        text
        and text
        not in " ".join(
            str(record.get(f) or "")
            for f in (
                "key",
                "entity_name",
                "object",
                "department",
                "municipality",
                "codigo_proceso",
            )
        ).lower()
    ):
        return False
    checks = {
        "group": record.get("group"),
        "department": record.get("department"),
        "category": (record.get("commercial") or {}).get("category"),
        "priority": (record.get("commercial") or {}).get("priority"),
        "documents": record.get("documents_status"),
        "source": record.get("source") if record.get("source") in {"secop1", "secop2"} else "other",
        "budget": (record.get("budget") or {}).get("status"),
    }
    for name, value in checks.items():
        if params.get(name) and params[name] != value:
            return False
    review = params.get("review")
    human = record.get("human") or {}
    if review == "none" and human.get("reviewed"):
        return False
    if review == "any" and not human.get("reviewed"):
        return False
    if (
        review in {"interesting", "not_interesting", "pending"}
        and human.get("commercial") != review
    ):
        return False
    return not (params.get("urgent") == "true" and not record.get("urgent"))


def recent_key(view):
    """Most recent first. Attention: entry into review, then discovery for older records whose
    original entry date is unknown (never invented)."""

    def stamp(value):
        try:
            return -datetime.fromisoformat(value).timestamp() if value else float("inf")
        except ValueError:
            return float("inf")

    if view == "attention":
        return lambda r: (
            stamp(r.get("review_entered_at")),
            stamp(r.get("first_seen_at")),
            r.get("deadline_at") or "9999",
            r["key"],
        )
    return lambda r: (stamp(r.get("first_seen_at")), r.get("deadline_at") or "9999", r["key"])


def sort_key(sort):
    def amount(record):
        try:
            return float(record.get("amount") or 0)
        except (TypeError, ValueError):
            return 0.0

    if sort == "deadline":
        return lambda r: (r.get("deadline_at") or "9999", r["key"])
    if sort == "amount_desc":
        return lambda r: (-amount(r), r["key"])
    if sort == "amount_asc":
        return lambda r: (amount(r), r["key"])
    if sort == "published_desc":
        return lambda r: (str(r.get("published_at") or ""), r["key"])
    return panel_module.order_key


def summary_item(record):
    item = {field: record.get(field) for field in LIST_FIELDS}
    commercial = record.get("commercial") or {}
    analysis = record.get("analysis") or {}
    item.update(
        commercial_category=commercial.get("category"),
        commercial_priority=commercial.get("priority"),
        commercial_confidence=commercial.get("confidence"),
        commercial_exclusion=commercial.get("exclusion"),
        formal_status=analysis.get("status"),
        finding=analysis.get("finding"),
        procedure=record.get("procedure"),
        human=record.get("human"),
        attention=record.get("attention"),
    )
    return item


def list_processes(store, params):
    panel = store.load()
    rows = [r for r in panel["records"] if matches(r, params)]
    sort = params.get("sort") or "recent"
    sort = sort if sort in SORTS else "recent"
    key = recent_key(params.get("view", "attention")) if sort == "recent" else sort_key(sort)
    rows.sort(key=key, reverse=sort == "published_desc")
    try:
        page = max(1, int(params.get("page", 1)))
        size = min(MAX_PAGE_SIZE, max(1, int(params.get("page_size", PAGE_SIZE))))
    except ValueError:
        page, size = 1, PAGE_SIZE
    start = (page - 1) * size
    return {
        "items": [summary_item(r) for r in rows[start : start + size]],
        "total": len(rows),
        "page": page,
        "page_size": size,
    }


def summary(store, *, hide_old_pending=False):
    panel = store.load()
    views = {view: 0 for view in VIEWS}
    options = {"department": set(), "category": set(), "group": set(), "documents": set()}
    for record in panel["records"]:
        view = record["view"]
        if not hide_old_document_pending(record, view, hide_old_pending):
            views[view] = views.get(view, 0) + 1
        views["attention"] += bool(record.get("attention"))
        views["new"] += bool(record.get("new_in_latest_run"))
        options["department"].add(record.get("department") or "")
        options["category"].add((record.get("commercial") or {}).get("category") or "")
        options["group"].add(record.get("group") or "")
        options["documents"].add(record.get("documents_status") or "")
    return {
        "generated_for": panel.get("generated_for"),
        "runs": panel.get("runs"),
        "commercial_profile": panel.get("commercial_profile"),
        "records": len(panel["records"]),
        "views": views,
        "options": {k: sorted(v for v in values if v) for k, values in options.items()},
        "refreshing": store.refreshing,
        "network_requests": 0,
        "latest_discovery": panel.get("latest_discovery"),
        "budget_policy": panel.get("budget_policy"),
        "review_entries_since": panel.get("review_entries_since"),
    }


def next_lot(store):
    proposal = panel_module.read_json(store.root / panel_module.PANEL_DIR / "next_lot.json", None)
    if proposal is None:
        return {"available": False, "lots": []}
    return {
        "available": True,
        "generated_for": proposal.get("generated_for"),
        "executes_nothing": True,
        "lots": [
            {
                k: lot.get(k)
                for k in (
                    "position",
                    "recommended",
                    "kind",
                    "source_run",
                    "batch_sha256",
                    "items",
                    "limits",
                    "budget",
                )
            }
            for lot in proposal.get("lots", [])
        ],
        "urgent_for_human_decision": proposal.get("urgent_for_human_decision", []),
        "size_blocked_for_human_review": proposal.get("size_blocked_for_human_review", []),
    }


def register_review(store, key, body, *, forbidden=(), now=None):
    record = store.record(key)
    if record is None:
        raise reviews_module.ReviewError("El proceso no figura en el panel nacional.")
    registry = reviews_module.load_registry(store.registry_path)
    entry = reviews_module.add_review(
        registry,
        key,
        experience=body.get("experience") or None,
        commercial=body.get("commercial") or None,
        note=str(body.get("note") or ""),
        evidence=[str(v) for v in body.get("evidence") or [] if str(v).strip()],
        documents=[str(v) for v in body.get("documents") or [] if str(v).strip()],
        reviewed_on=body.get("date") or None,
        reviewer="titular EN-01",
        supersede=bool(body.get("supersede")),
        forbidden=forbidden,
        now=now,
    )
    with store.lock:
        reviews_module.save_registry(registry, store.registry_path)
    store.load()
    return {"review": entry, "process": store.record(key)}


def rebuild_panel(store):
    """Synchronous offline rebuild used after a run from the interface."""
    panel = panel_module.consolidate(store.root, now=datetime.now(BOGOTA))
    panel_module.write_panel(store.root, panel)
    store.load()


def refresh_panel(store):
    """Offline rebuild from the stored runs (no network)."""
    if store.refreshing:
        return False

    def work():
        try:
            panel = panel_module.consolidate(store.root, now=datetime.now(BOGOTA))
            panel_module.write_panel(store.root, panel)
        finally:
            store.refreshing = False
            store.load()

    store.refreshing = True
    threading.Thread(target=work, daemon=True).start()
    return True


LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def make_handler(store, forbidden=(), runs=None, documents=None, secop1=None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "EurekaNacional/1"

        def log_message(self, fmt, *args):  # quiet: no request logging of query strings
            return

        def reply(self, status, payload):
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def route(self):
            parts = urlsplit(self.path)
            if not parts.path.startswith(PREFIX):
                return None, None, None
            params = {k: v[-1] for k, v in parse_qs(parts.query).items()}
            return parts.path[len(PREFIX) :].rstrip("/") or "/", params, parts

        def do_GET(self):
            path, params, _ = self.route()
            if path is None:
                return self.reply(HTTPStatus.NOT_FOUND, {"detail": "Ruta fuera de la API nacional"})
            if path == "/summary":
                return self.reply(
                    HTTPStatus.OK,
                    summary(
                        store, hide_old_pending=params.get("hide_old_document_pending") == "true"
                    ),
                )
            if path == "/processes":
                return self.reply(HTTPStatus.OK, list_processes(store, params))
            if path == "/next-lot":
                return self.reply(HTTPStatus.OK, next_lot(store))
            if match := re.fullmatch(r"/processes/(.+)", path):
                record = store.record(unquote(match[1]))
                if record is None:
                    return self.reply(HTTPStatus.NOT_FOUND, {"detail": "Proceso no encontrado"})
                return self.reply(HTTPStatus.OK, record)
            if path == "/run/status" and runs is not None:
                return self.reply(HTTPStatus.OK, runs.status())
            if path == "/documents/status" and documents is not None:
                return self.reply(HTTPStatus.OK, documents.status())
            if path == "/secop1/status" and secop1 is not None:
                return self.reply(HTTPStatus.OK, secop1.status())
            return self.reply(HTTPStatus.NOT_FOUND, {"detail": "Ruta no encontrada"})

        def local_request(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return self.client_address[0] in {"127.0.0.1", "::1"} and host in LOCAL_HOSTS

        def small_body(self):
            try:
                length = min(int(self.headers.get("Content-Length") or 0), 2_000)
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return None
            return body if isinstance(body, dict) else {}

        def documents_action(self, path):
            if documents is None or not self.local_request():
                return self.reply(HTTPStatus.FORBIDDEN, {"detail": "Acción solo local"})
            body = self.small_body()
            if body is None:
                return self.reply(HTTPStatus.BAD_REQUEST, {"detail": "Cuerpo inválido"})
            if path == "/documents/cancel":
                result = documents.cancel(after_batch=body.get("after_batch") is True)
                return self.reply(
                    HTTPStatus.ACCEPTED if result["accepted"] else HTTPStatus.CONFLICT, result
                )
            if path == "/documents/readiness":
                # Only a server-defined scope can be chosen («pending», «run», «urgent» or
                # «secop2_lotes»); urgent and bounded plans are limited to the processes
                # selected (keys, never commands), a bounded one also to its number of batches.
                scope = body.get("scope")
                scope = (
                    scope if scope in {"pending", "run", "urgent", "secop2_lotes"} else "pending"
                )
                return self.reply(
                    HTTPStatus.OK,
                    documents.readiness(scope, body.get("selected"), body.get("batches")),
                )
            # Only the confirmation id is read; commands and items come from the server plan.
            result = documents.start(
                body.get("confirmation_id") if isinstance(body, dict) else None
            )
            status = HTTPStatus.ACCEPTED if result["started"] else HTTPStatus.CONFLICT
            return self.reply(status, result)

        def manual_document(self, params):
            """Governing PDF attached by the operator: raw body, bounded size, local only."""
            if documents is None or not self.local_request():
                return self.reply(HTTPStatus.FORBIDDEN, {"detail": "Acción solo local"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self.reply(HTTPStatus.BAD_REQUEST, {"detail": "Cuerpo inválido"})
            if not 0 < length <= MANUAL_UPLOAD_MAX:
                return self.reply(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"started": False, "reason": "supera_el_tamano_maximo"},
                )
            if (self.headers.get("Content-Type") or "").split(";")[0] != "application/pdf":
                return self.reply(
                    HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"started": False, "reason": "no_es_un_pdf"}
                )
            payload = self.rfile.read(length)
            result = documents.attach_manual(params.get("key"), payload)
            status = HTTPStatus.ACCEPTED if result["started"] else HTTPStatus.CONFLICT
            return self.reply(status, result)

        def secop1_action(self, path):
            if secop1 is None or not self.local_request():
                return self.reply(HTTPStatus.FORBIDDEN, {"detail": "Acción solo local"})
            body = self.small_body()
            if body is None:
                return self.reply(HTTPStatus.BAD_REQUEST, {"detail": "Cuerpo inválido"})
            if path == "/secop1/readiness":
                return self.reply(HTTPStatus.OK, secop1.readiness(str(body.get("run") or "")))
            if path == "/secop1/start":
                result = secop1.start(body.get("confirmation_id"))
                ok = result["started"]
            elif path == "/secop1/operator-ready":
                result = secop1.operator_ready()
                ok = result["accepted"]
            elif path == "/secop1/confirm":
                result = secop1.confirm(body.get("batch_sha256"))
                ok = result["accepted"]
            else:
                result = secop1.stop()
                ok = result["accepted"]
            return self.reply(HTTPStatus.ACCEPTED if ok else HTTPStatus.CONFLICT, result)

        def run_action(self, path):
            if runs is None or not self.local_request():
                return self.reply(HTTPStatus.FORBIDDEN, {"detail": "Acción solo local"})
            if path == "/run/readiness":
                body = self.small_body() or {}
                return self.reply(HTTPStatus.OK, runs.readiness(str(body.get("mode") or "full")))
            try:
                length = min(int(self.headers.get("Content-Length") or 0), 2_000)
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self.reply(HTTPStatus.BAD_REQUEST, {"detail": "Cuerpo inválido"})
            # Only the confirmation id is read; any other field from the browser is ignored.
            result = runs.start(body.get("confirmation_id") if isinstance(body, dict) else None)
            status = HTTPStatus.ACCEPTED if result["started"] else HTTPStatus.CONFLICT
            return self.reply(status, result)

        def do_POST(self):
            path, params, _ = self.route()
            # Same-origin guard: browsers cannot send this custom header cross-site without
            # a CORS preflight, which this server never grants.
            if path is None or self.headers.get(CSRF_HEADER) != "1":
                return self.reply(HTTPStatus.FORBIDDEN, {"detail": "Solicitud no permitida"})
            if path in {"/run/readiness", "/run/start"}:
                return self.run_action(path)
            if path in {"/documents/readiness", "/documents/start", "/documents/cancel"}:
                return self.documents_action(path)
            if path == "/documents/manual":
                return self.manual_document(params)
            if path in {
                "/secop1/readiness",
                "/secop1/start",
                "/secop1/operator-ready",
                "/secop1/confirm",
                "/secop1/stop",
            }:
                return self.secop1_action(path)
            if path == "/refresh":
                started = refresh_panel(store)
                return self.reply(HTTPStatus.ACCEPTED, {"started": started})
            if match := re.fullmatch(r"/reviews/(.+)", path):
                try:
                    length = min(int(self.headers.get("Content-Length") or 0), 20_000)
                    body = json.loads(self.rfile.read(length) or b"{}")
                    result = register_review(store, unquote(match[1]), body, forbidden=forbidden)
                except reviews_module.ReviewError as error:
                    return self.reply(HTTPStatus.UNPROCESSABLE_ENTITY, {"detail": str(error)})
                except (ValueError, TypeError):
                    return self.reply(HTTPStatus.BAD_REQUEST, {"detail": "Cuerpo inválido"})
                return self.reply(HTTPStatus.CREATED, result)
            return self.reply(HTTPStatus.NOT_FOUND, {"detail": "Ruta no encontrada"})

    return Handler


def main(argv=None):
    import eureka_nacional_en01 as runner

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args(argv)
    forbidden = []
    try:
        from public_procurement.licitaciones_cdp.configuration import resolve_profile_id

        forbidden.append(resolve_profile_id(None))
    except Exception:  # noqa: S110 - no configured profile is fine offline
        pass
    store = Store(runner.OUTPUT_ROOT)
    store.load()
    runs = RunController(runner.OUTPUT_ROOT, refresh=lambda: rebuild_panel(store))
    flows = DocumentFlow(runner.OUTPUT_ROOT, refresh=lambda: rebuild_panel(store))
    assist = Secop1Assist(runner.OUTPUT_ROOT, refresh=lambda: rebuild_panel(store))
    server = ThreadingHTTPServer(
        ("127.0.0.1", args.port), make_handler(store, forbidden, runs, flows, assist)
    )
    print(f"API nacional (solo lectura local) en http://127.0.0.1:{args.port}{PREFIX}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
