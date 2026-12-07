"""Document analysis of the latest run's new eligible processes, from the local interface.

Discovery -> commercial filter -> inventory -> governing-document acquisition -> analysis ->
finding -> human review. This module only chains the EXISTING validated commands with fixed
arguments; the browser sends nothing but a single-use confirmation bound to the plan it was
shown. One flow at a time, sharing the national lock with the search (never both at once).

Scope (priority: documentary coverage over local processing time):

* One confirmation authorizes an explicit, finite set: every eligible process of the latest
  run («run») or of the whole pending queue («pending»), up to ``AUTHORIZATION_CEILING``.
  The set is processed in technical batches of ``MAX_PROCESSES`` (SECOP II) and lots of
  ``SECOP1_LOT`` (SECOP I inventory), with persistent progress, cancellation and a safe pause
  when the authenticated session needs the operator. Nothing else is executed.
* Order: closings within 6 h first (never excluded silently: if they cannot be analysed in
  time they stay listed as urgent and unresolved, with the public link), then by closing day,
  commercial priority A before B and closing time. Human-reviewed, already analysed, closed
  or over-budget processes are left out with their reason.
* SECOP II: inventory (``eureka_nacional_inventory_batch``, passive preflight before every
  batch; its hard limit is the plan's own worst case), governing-document acquisition
  (``eureka_nacional_targeted_documents``: direct GET, Edge only after HTTP 403, 10 MiB / 12 s
  per document, one attempt per document ever) and local reading (selective sections first,
  then extended 12 pages at a time until the governing document is complete or conclusive).
  A held governing document whose reading stayed partial under an earlier, more limited
  reading policy is read again (no download).
* SECOP I: inventory through the existing recovery (lots of 5, one unit per constancia);
  acquisition stays assisted (operator login) or the operator attaches the governing PDF.
* A governing PDF the operator attaches (inaccessible, heavy or SECOP I documents) is
  validated (PDF signature, size) and analysed at once with the same reader.

Credits are internal processing-control units, never provider money. Nothing is retried
automatically; a failed step stops the flow and keeps its result. Documents already held or
attempted are never downloaded again, so a later flow resumes only what is still pending.
"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import eureka_nacional_en01 as runner
import eureka_nacional_inventory_batch as inventory_batch
import eureka_nacional_next_lot as next_lot
import eureka_nacional_panel as panel_module
import eureka_nacional_secop1_flow as reader
import eureka_nacional_targeted_documents as targeted
import eureka_nacional_ui_run as ui_run
from eureka_nacional_budget import OVER_LIMIT
from licitaciones_freshness import BOGOTA

FLOWS_DIR = panel_module.FLOWS_DIR
MAX_PROCESSES = 8
MIN_LEAD = timedelta(hours=6)
CONFIRMATION_SECONDS = 600
SCRIPTS = Path(__file__).resolve().parent
TESSERACT = os.environ.get("EUREKA_TESSERACT", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
STEP_TIMEOUTS = {
    "cola_secop1": 180,
    "inventario_secop1": 420,
    "reevaluacion": 180,
    "inventario_plan": 120,
    "inventario_preflight": 180,
    "inventario": inventory_batch.DURATION_SECONDS + 120,
    "rectores_plan": 120,
    "descarga": 420,
    # The reader's own run limit plus margin: a complete reading of eight governing PDFs.
    "analisis": reader.RUN_OCR_SECONDS + 300,
    "manual": 60,
}
LABELS = {
    "cola_secop1": "Preparar la cola SECOP I de la corrida (sin conexión)",
    "inventario_secop1": "Inventariar SECOP I en Licitaciones.info (máximo 5)",
    "reevaluacion": "Preparar la ventana de la corrida (sin conexión)",
    "inventario_plan": "Planear el inventario de documentos",
    "inventario_preflight": "Comprobar la sesión antes del inventario (pasiva)",
    "inventario": "Inventariar documentos en Licitaciones.info",
    "panel": "Actualizar el panel (sin conexión)",
    "rectores_plan": "Planear la descarga de documentos rectores",
    "descarga": "Descargar documentos rectores desde SECOP II",
    "analisis": "Analizar los documentos rectores (texto y OCR local)",
    "manual": "Registrar el documento rector aportado por el operador (sin conexión)",
}


def now_iso():
    return datetime.now(BOGOTA).isoformat(timespec="seconds")


def python(script, *args):
    return [sys.executable, str(SCRIPTS / script), *map(str, args)]


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


# Pending reasons that need a person (never retried automatically) and those the flow can
# advance with the existing commands.
MANUAL_REASONS = {
    "secop1_inventario_pendiente",
    "requiere_adquisicion_asistida",
    "bloqueado_por_tamano",
    "inventario_incompleto",
    "inventario_fallido",
    "documento_inaccesible",
    "sin_rector_identificado",
    "analisis_pendiente",
    "lectura_parcial",
}
AUTOMATIC_REASONS = {"no_iniciado", "diferido_por_limite_del_lote", "rector_no_descargado"}
# Reasons for which the operator may attach the governing PDF from the interface.
ATTACHABLE_REASONS = {
    "requiere_adquisicion_asistida",
    "bloqueado_por_tamano",
    "documento_inaccesible",
    "lectura_parcial",
    "lectura_parcial_politica_vigente",
    "analisis_pendiente",
}
MANUAL_MAX_BYTES = {"secop2": targeted.MAX_GOVERNING_BYTES, "secop1": targeted.DEFAULT_MAX_BYTES}
URGENT = timedelta(hours=48)
# Reasons that cover hundreds of stored records: counted, not listed in the preview.
BULK_REASONS = {"cuantia_igual_o_superior_al_limite", "fuera_del_alcance_comercial"}
OPERATIONAL_VIEWS = {"open", "validity_review"}


def exclusion(record, now):
    """Why a pending process does not enter the document work, or None."""
    human = record.get("human") or {}
    deadline = panel_module.parse_deadline(record.get("deadline_at"))
    if (record.get("budget") or {}).get("status") == OVER_LIMIT:
        return "cuantia_igual_o_superior_al_limite"
    if record.get("validity") == "closed" or (deadline is not None and deadline <= now):
        return "cerrado"  # before the view: a closed process moves to history
    if record.get("view") not in OPERATIONAL_VIEWS or record.get("exclusion_reasons"):
        return "fuera_del_alcance_comercial"
    if human.get("reviewed"):
        return "revision_humana_registrada"
    if record.get("analysis") and record.get("pending_reason") != "lectura_parcial":
        return "evidencia_documental_ya_disponible"
    if deadline is not None and deadline <= now:
        return "cerrado"
    if record.get("source") not in {"secop1", "secop2"}:
        return "fuente_no_secop"
    if hidden_old_pending(record):
        return "pendiente_antiguo_oculto"
    return None


def hidden_old_pending(record):
    """The reversible cleanup of old document pendings stays in force here too."""
    from eureka_nacional_api import hide_old_document_pending

    return hide_old_document_pending(record, record.get("view"), True)


def held_rector(record):
    """Held governing PDF of a record (downloaded or attached), or None."""
    for doc in record.get("documents") or []:
        if (doc.get("role") == "primary" or doc.get("role_hint") == "primary") and doc.get("held"):
            return doc
    return None


def rereadable(record):
    """A held SECOP II governing PDF not analysed yet, or read partially under an earlier and
    more limited reading policy: it is read again locally (no download)."""
    reason = record.get("pending_reason")
    if record.get("source") != "secop2" or held_rector(record) is None:
        return False
    if reason == "analisis_pendiente":
        return True
    policy = (record.get("analysis") or {}).get("reading_policy")
    return reason == "lectura_parcial" and policy != reader.READING_STRATEGY


def stage(record):
    """Next automatic step, or (None, reason a person must act)."""
    reason = record.get("pending_reason")
    if rereadable(record):
        return "lectura", None
    if reason == "lectura_parcial":
        # Already read with the current policy: assisted review or an attached legible copy.
        return None, "lectura_parcial_politica_vigente"
    if reason in MANUAL_REASONS or record.get("source") == "secop1":
        return None, reason if reason in MANUAL_REASONS else "requiere_adquisicion_asistida"
    if record.get("inventory") != "complete":
        return "inventario", None
    doc, why = next_lot.governing_candidate(record)
    if doc is not None:
        return "rector", None
    return None, {
        "rector_ya_descargado": "analisis_pendiente",
        "intento_ya_consumido": "documento_inaccesible",
    }.get(why, why)


def source_run(record):
    """Latest discovery run that observed the process (inventory plans start from it)."""
    return record.get("last_seen_run") or record.get("first_seen_run")


def summary(record, **extra):
    return {
        "key": record["key"],
        "source": record.get("source"),
        "entity_name": record.get("entity_name"),
        "object": (record.get("object") or "")[:160],
        "department": record.get("department"),
        "amount_cop": (record.get("budget") or {}).get("amount_cop"),
        "budget_status": (record.get("budget") or {}).get("status"),
        "deadline_at": record.get("deadline_at"),
        "validity": record.get("validity"),
        "first_seen_at": record.get("first_seen_at"),
        "pending_reason": record.get("pending_reason"),
        "previously_deferred": bool(record.get("deferred_by_lot")),
        "url": record.get("url"),
        **extra,
    }


# One confirmation covers an explicit finite set. The ceiling only bounds a runaway plan
# (the 05-12 run had 195 new eligible processes); it is not a processing budget.
AUTHORIZATION_CEILING = 400
SECOP1_LOT = 5  # SECOP I inventory: existing maximum per technical lot
BOUNDED = "secop2_lotes"  # bounded authorization: SECOP II only, listed processes, N batches
SCOPES = {"pending", "run", "urgent", BOUNDED}


def closing_soon(record, now):
    deadline = panel_module.parse_deadline(record.get("deadline_at"))
    return deadline is not None and now < deadline and deadline - now < MIN_LEAD


REASONABLE_MARGIN = timedelta(hours=24)
SHORT_MARGIN_END = timedelta(hours=72)
WEEK = timedelta(days=7)
URGENT_SELECTION = "seleccion_manual_urgente"
MAX_SELECTED_KEYS = 50
MAX_AUTHORIZED_BATCHES = 6


def operational_priority(record, now):
    """Order of the document work, for «pending» and «run» alike: closing in 24–72 h, 3–7 days,
    more than 7 days, then 6–24 h; within 6 h only on explicit urgent selection (they never
    take the first batches); without a closing date (validity to verify) last. Same band and
    closing day: commercial A before B, then previously deferred before new ones (they never
    fall behind an equivalent process), then closing time, discovery and key."""
    deadline = panel_module.parse_deadline(record.get("deadline_at"))
    if record.get("validity") != "open" or deadline is None:
        band, day = 5, "9999"
    else:
        left = deadline - now
        if left < MIN_LEAD:
            band = 4
        elif left < REASONABLE_MARGIN:
            band = 3
        elif left < SHORT_MARGIN_END:
            band = 0
        elif left < WEEK:
            band = 1
        else:
            band = 2
        day = deadline.astimezone(BOGOTA).date().isoformat()
    commercial = {"A": 0, "B": 1}.get((record.get("commercial") or {}).get("priority"), 2)
    return (
        band,
        day,
        commercial,
        0 if record.get("deferred_by_lot") else 1,
        deadline.isoformat() if deadline else "9999",
        record.get("first_seen_at") or "",
        record["key"],
    )


def secop1_inventory_ready(record):
    """SECOP I process whose documents have not been inventoried yet (no assisted step)."""
    return record.get("source") == "secop1" and record.get("documents_status") == "sin_inventario"


def build_plan(panel, now, scope="pending", selected=None, max_batches=None):
    """Document work for an explicit finite set: every eligible process of the latest national
    run («run») or of the pending queue («pending»), in technical batches, under a single
    confirmation that lists every external operation it can perform. Processes closing within
    6 h are listed apart and only enter an «urgent» plan, limited to the ones selected.
    «secop2_lotes» is a bounded authorization: only SECOP II, only the processes listed, at most
    ``max_batches`` technical batches; nothing is substituted and SECOP I is never touched."""
    if scope not in SCOPES:
        raise ValueError("Alcance de plan desconocido.")
    records = panel.get("records", [])
    latest = {}
    if scope == "run":
        latest = panel.get("latest_discovery") or {}
        wanted = set(latest.get("new_candidates") or [])
        universe = [r for r in records if r["key"] in wanted]
    else:
        universe = [r for r in records if r.get("pending_reason") and r.get("validity") != "closed"]
    chosen = set(selected or [])
    if scope == "urgent":
        universe = [r for r in universe if closing_soon(r, now) and r["key"] in chosen]
    bounded = scope == BOUNDED
    if bounded:
        max_batches = max(1, min(int(max_batches or 1), MAX_AUTHORIZED_BATCHES))
        universe = [r for r in universe if r["key"] in chosen]

    candidates, secop1, manual, excluded, urgent, selectable = [], [], [], [], [], []
    for record in sorted(universe, key=lambda r: operational_priority(r, now)):
        reason = exclusion(record, now)
        if reason is None and record.get("validity") == "closed":
            reason = "cerrado"
        if reason is not None:
            excluded.append(summary(record, reason=reason))
            continue
        soon = closing_soon(record, now)
        inventory_secop1 = secop1_inventory_ready(record)
        step, why = ("inventario_secop1", None) if inventory_secop1 else stage(record)
        if soon and step is not None and scope != "urgent":
            # Never consumes the first batches: it waits for an explicit urgent selection.
            row = summary(
                record,
                reason=URGENT_SELECTION,
                stage=step,
                commercial_priority=(record.get("commercial") or {}).get("priority"),
                closing_soon=True,
            )
            selectable.append(row)
            urgent.append(row)
            continue
        if inventory_secop1 and bounded:
            excluded.append(summary(record, reason="fuente_no_autorizada"))
            continue
        if inventory_secop1:
            secop1.append(record)
            if soon:
                urgent.append(summary(record, reason="secop1_inventario_pendiente"))
            continue
        if step is None:
            manual.append(summary(record, reason=why, attachable=why in ATTACHABLE_REASONS))
            if soon:
                urgent.append(summary(record, reason=why))
        else:
            candidates.append((record, step))
            if soon:
                urgent.append(summary(record, reason="en_esta_autorizacion"))

    # Urgent ones are read strictly by the closest closing (no commercial reordering).
    def closest(row):
        return (row.get("deadline_at") or "9999", row["key"])

    urgent.sort(key=closest)
    selectable.sort(key=closest)
    capacity = max(0, AUTHORIZATION_CEILING - len(secop1))
    if bounded:
        capacity = min(capacity, max_batches * MAX_PROCESSES)
    items = [
        summary(
            record,
            stage=step,
            source_run=source_run(record),
            batch=index // MAX_PROCESSES + 1,
            commercial_priority=(record.get("commercial") or {}).get("priority"),
            closing_soon=closing_soon(record, now),
        )
        for index, (record, step) in enumerate(candidates[:capacity])
    ]
    deferred = [
        summary(
            record,
            stage=step,
            reason="excede_los_lotes_autorizados"
            if bounded
            else "limite_de_seguridad_de_la_autorizacion",
        )
        for record, step in candidates[capacity:]
    ]
    # A technical lot holds processes of one run and one band, so a lot never mixes a close
    # with a later closing; lots then follow the priority of their first process.
    lots = {}
    for record in secop1[:AUTHORIZATION_CEILING]:
        band = operational_priority(record, now)[0]
        lots.setdefault((source_run(record), band), []).append(record)
    chunks = []
    for (run, _band), group in lots.items():
        for start in range(0, len(group), SECOP1_LOT):
            chunks.append((run, group[start : start + SECOP1_LOT]))
    chunks.sort(key=lambda chunk: operational_priority(chunk[1][0], now))
    secop1_lots = [
        {
            "source_run": run,
            "constancias": [r["key"].removeprefix("secop1:") for r in chunk],
            "items": [
                summary(
                    r,
                    stage="inventario_secop1",
                    commercial_priority=(r.get("commercial") or {}).get("priority"),
                    closing_soon=closing_soon(r, now),
                )
                for r in chunk
            ],
        }
        for run, chunk in chunks
    ]
    batches = max((i["batch"] for i in items), default=0)
    secop1_count = sum(len(lot["constancias"]) for lot in secop1_lots)
    inventory_groups = Counter(
        (i["batch"], i["source_run"]) for i in items if i["stage"] == "inventario"
    )
    plan = {
        "scope": scope,
        "run": latest.get("run"),
        "items": items,
        "batches": batches,
        "secop1_lots": secop1_lots,
        "deferred": deferred,
        "manual": manual,
        "excluded": excluded,
        "urgent": urgent,
        "urgent_selectable": selectable,
        "counts": {
            "pending_eligible": len(candidates) + len(manual) + len(secop1) + len(selectable),
            "urgent_selectable": len(selectable),
            "automatic": len(candidates),
            "next_batch": len(items),
            "deferred": len(deferred),
            "manual": len(manual),
            "excluded": len(excluded),
            "batches": batches,
            "secop1_inventory": secop1_count,
            "urgent": len(urgent),
            "by_source": dict(
                sorted(
                    Counter(
                        r.get("source")
                        for r in universe
                        if exclusion(r, now) is None and r.get("validity") != "closed"
                    ).items()
                )
            ),
        },
        "excluded_by_reason": dict(sorted(Counter(e["reason"] for e in excluded).items())),
        # Every operation this confirmation can authorize; nothing beyond it is executed.
        "authorized": {
            "secop2_processes": len(items),
            "secop2_batches": batches,
            "secop2_inventory_processes": sum(inventory_groups.values()),
            "secop2_inventory_credits_max": sum(
                1 + inventory_batch.INVENTORY_PAGE_LIMIT * n for n in inventory_groups.values()
            ),
            # Usual cost of an inventory: one bootstrap plus about two credits per process.
            "secop2_inventory_credits_expected": sum(1 + 2 * n for n in inventory_groups.values()),
            "secop2_document_downloads_max": sum(
                1 for i in items if i["stage"] in {"inventario", "rector"}
            ),
            "secop2_rereadings": sum(1 for i in items if i["stage"] == "lectura"),
            "secop1_inventory_processes": secop1_count,
            "secop1_inventory_lots": len(secop1_lots),
            "secop1_inventory_credits_max": secop1_count,
            "secop1_document_downloads": 0,
        },
        "limits": {
            "processes": MAX_PROCESSES,
            "authorization_ceiling": AUTHORIZATION_CEILING,
            "secop1_lot": SECOP1_LOT,
            "inventory_pages_per_process": inventory_batch.INVENTORY_PAGE_LIMIT,
            "inventory_seconds": inventory_batch.DURATION_SECONDS,
            "document_max_mib": targeted.DEFAULT_MAX_BYTES // (1024 * 1024),
            "document_seconds": 12,
            "ocr_pages_initial": reader.GOVERNING_OCR_PAGES,
            "ocr_extension_pages": reader.EXTENSION_PAGES,
            "ocr_pages_per_document_max": reader.MAX_DOCUMENT_OCR_PAGES,
            "ocr_run_pages": reader.RUN_OCR_PAGES,
            "ocr_run_seconds": reader.RUN_OCR_SECONDS,
            "retries": 0,
        },
        "needs_session": bool(secop1_lots) or any(i["stage"] == "inventario" for i in items),
    }
    if bounded:
        # Every listed process not in the batches is reported with its reason: never replaced.
        reasons = {
            e["key"]: e["reason"]
            for e in [*excluded, *manual, *selectable, *deferred]
            if e["key"] in chosen
        }
        planned = {i["key"] for i in items}
        plan["authorization"] = {
            "source": "secop2",
            "max_batches": max_batches,
            "selected": sorted(chosen),
            "omitted": [
                {"key": key, "reason": reasons.get(key, "ya_no_pendiente")}
                for key in sorted(chosen - planned)
            ],
        }
    plan["plan_sha256"] = digest(
        {
            "scope": scope,
            "selected": sorted(chosen) if scope in {"urgent", BOUNDED} else [],
            "max_batches": max_batches if bounded else None,
            "items": [(i["key"], i["stage"], i.get("source_run"), i["batch"]) for i in items],
            "secop1": [(lot["source_run"], lot["constancias"]) for lot in secop1_lots],
        }
    )
    return plan


def selected_keys(selected):
    """Process keys chosen in the interface: strings only, bounded; never commands."""
    if not isinstance(selected, list):
        return []
    keys = [k for k in selected if isinstance(k, str) and 0 < len(k) <= 64]
    return sorted(set(keys))[:MAX_SELECTED_KEYS]


def bounded_batches(value):
    """Maximum technical batches of a bounded authorization: an integer from 1 to the ceiling."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 1
    return max(1, min(value, MAX_AUTHORIZED_BATCHES))


def default_execute(argv, timeout):
    result = subprocess.run(  # noqa: S603 - fixed local scripts, no browser input
        argv,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        cwd=str(SCRIPTS.parent),
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    return result.returncode


class DocumentFlow:
    def __init__(
        self,
        root,
        *,
        execute=default_execute,
        check=None,
        refresh=None,
        consolidate=None,
        clock=time,
        now=None,
    ):
        self.root = Path(root)
        self.dir = self.root / panel_module.PANEL_DIR / FLOWS_DIR
        self.execute = execute
        self.check = check or ui_run.RunController(self.root)._check_readiness
        self.refresh = refresh or self._refresh_panel
        self.consolidate = consolidate or (lambda: panel_module.consolidate(self.root))
        self.clock = clock
        self.now = now or (lambda: datetime.now(BOGOTA))
        self.lock = threading.Lock()
        self.confirmations = {}
        self.active = None
        self.cancel_requested = False
        self.stop_after_batch = False

    # ------------------------------------------------------------ plan and confirmation

    def plan(self, scope="pending", selected=None, batches=None):
        panel = panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {})
        return build_plan(panel or {"records": []}, self.now(), scope, selected, batches)

    def _busy(self):
        return self.active is not None or self._lock_path().exists()

    def readiness(self, scope="pending", selected=None, batches=None):
        scope = scope if scope in SCOPES else "pending"
        # Urgent and bounded plans cover only processes the operator saw and chose expressly.
        chosen = selected_keys(selected) if scope in {"urgent", BOUNDED} else None
        limit = bounded_batches(batches) if scope == BOUNDED else None
        plan = self.plan(scope, chosen, limit)
        public = {
            **plan,
            "excluded": [e for e in plan["excluded"] if e["reason"] not in BULK_REASONS],
        }
        payload = {"plan": public, "busy": self._busy(), "ready": False, "checks": []}
        if payload["busy"] or not (plan["items"] or plan["secop1_lots"]):
            return payload
        if plan["needs_session"]:
            result = self.check()
            payload["checks"] = result.get("checks", [])
            payload["ready"] = bool(result.get("ready"))
        else:
            payload["ready"] = True
        if payload["ready"]:
            token = secrets.token_urlsafe(18)
            with self.lock:
                self.confirmations = {
                    token: (self.clock.time(), plan["plan_sha256"], plan["scope"], chosen, limit)
                }
            payload["confirmation_id"] = token
        return payload

    def start(self, confirmation_id):
        with self.lock:
            issued = self.confirmations.pop(str(confirmation_id or ""), None)
            if issued is None or self.clock.time() - issued[0] > CONFIRMATION_SECONDS:
                return {"started": False, "reason": "confirmacion_invalida_o_vencida"}
            plan = self.plan(issued[2], issued[3], issued[4])
            if plan["plan_sha256"] != issued[1]:
                return {"started": False, "reason": "el_plan_cambio_vuelva_a_revisarlo"}
            if self._busy():
                return {"started": False, "reason": "corrida_activa"}
            self.dir.mkdir(parents=True, exist_ok=True)
            try:
                with self._lock_path().open("x", encoding="utf-8") as handle:
                    handle.write(now_iso())
            except FileExistsError:
                return {"started": False, "reason": "corrida_activa"}
            flow_id = datetime.now(BOGOTA).strftime("%Y%m%dT%H%M%S")
            record = {
                "flow_id": flow_id,
                "status": "ejecutando",
                "started_at": now_iso(),
                "plan": plan,
                "steps": [],
            }
            self.active = record
            self._save(record)
        threading.Thread(target=self._run, args=(record,), daemon=True).start()
        return {"started": True, "flow_id": flow_id}

    # ------------------------------------------------------------ execution

    def cancel(self, after_batch=False):
        """Stop at the next safe point: between steps, or (``after_batch``) once the current
        technical batch is complete. What is done stays recorded."""
        with self.lock:
            if self.active is None:
                return {"accepted": False, "reason": "sin_analisis_activo"}
            if after_batch:
                self.stop_after_batch = True
                self.active["stop_after_batch_requested_at"] = now_iso()
            else:
                self.cancel_requested = True
                self.active["cancel_requested_at"] = now_iso()
        return {"accepted": True}

    def _stop_point(self, record):
        """Batch boundary: honour «stop when the current batch is complete»."""
        if self.stop_after_batch and record["batch_results"]:
            raise StoppedAfterBatchError()

    def _step(self, record, name, argv=None, action=None, accept=(0,)):
        if self.cancel_requested:
            raise CancelledError()
        step = {
            "name": name,
            "label": LABELS[name],
            "status": "ejecutando",
            "started_at": now_iso(),
        }
        record["steps"].append(step)
        self._save(record)
        try:
            if argv is not None:
                code = self.execute(argv, STEP_TIMEOUTS.get(name, 300))
                step["exit_code"] = code
                ok = code in accept
            else:
                step["detail"] = action()
                ok = True
        except subprocess.TimeoutExpired:
            step["error"], ok = "tiempo_maximo", False
        except Exception as error:
            step["error"], ok = type(error).__name__, False
        step.update(status="ok" if ok else "fallido", finished_at=now_iso())
        self._save(record)
        if not ok:
            raise StepFailedError(name)
        return step.get("exit_code")

    def _run(self, record):
        plan = record["plan"]
        suffix = "ui" + record["flow_id"][2:8] + record["flow_id"][9:13]
        record["batch_results"] = []
        try:
            # The first SECOP II batch gives documentary results early; SECOP I inventory
            # follows it, unless only SECOP I closes within 6 h (closings first, any source).
            lots = plan.get("secop1_lots") or []
            secop1_urgent = any(i.get("closing_soon") for lot in lots for i in lot["items"])
            secop2_urgent = any(i.get("closing_soon") for i in plan["items"][:MAX_PROCESSES])
            secop1_first = bool(lots) and (
                not plan["items"] or (secop1_urgent and not secop2_urgent)
            )
            if secop1_first:
                self._secop1_inventory(record, plan, suffix)
            for batch in range(1, (plan.get("batches") or 1) + 1):
                items = [i for i in plan["items"] if i.get("batch", 1) == batch]
                if not items:
                    continue
                self._stop_point(record)
                record["current_batch"] = batch
                self._save(record)
                self._batch(record, items, f"{suffix}b{batch}")
                self._step(record, "panel", action=self._refresh_detail)
                record["batch_results"].append({"batch": batch, "outcomes": self._outcomes(items)})
                self._save(record)
                if batch == 1 and lots and not secop1_first:
                    self._stop_point(record)
                    self._secop1_inventory(record, plan, suffix)
            record["status"] = "finalizada"
        except StoppedAfterBatchError:
            record.update(
                status="detenida_por_solicitud",
                stop_reason="solicitud_del_operador_tras_completar_el_lote",
                completed_batches=[b["batch"] for b in record["batch_results"]],
            )
        except CancelledError:
            record.update(status="cancelada", cancel_reason="interrupcion_del_operador")
        except PausedError as paused:
            record.update(status="pausada", pause_reason=paused.reason)
        except StepFailedError as failed:
            record.update(status="detenida", failed_step=failed.name)
        except Exception as error:
            record.update(status="detenida", error=type(error).__name__)
        finally:
            try:
                self.refresh()
                record["outcomes"] = self._outcomes(
                    plan["items"] + [i for lot in plan.get("secop1_lots", []) for i in lot["items"]]
                )
                record["panel_refreshed"] = True
            except Exception as error:
                record["refresh_error"] = type(error).__name__
            record["unresolved"] = self._unresolved(record)
            record["finished_at"] = now_iso()
            self._save(record)
            with self.lock:
                self.active = None
                self.cancel_requested = False
                self.stop_after_batch = False
                self._lock_path().unlink(missing_ok=True)

    def _unresolved(self, record):
        """Processes of the authorized set still without a documentary reading, with the
        reason: the flow is never reported as complete while they stay unexplained."""
        rows = [
            o
            for o in record.get("outcomes") or []
            if o.get("pending_reason") or o.get("group") in (None, "not_analyzed")
        ]
        return {
            "count": len(rows),
            "by_reason": dict(
                sorted(Counter(o.get("pending_reason") or "sin_lectura" for o in rows).items())
            ),
        }

    def _secop1_inventory(self, record, plan, suffix):
        """SECOP I inventory through the existing recovery, from the run's candidate queue
        (processes the original run did not select). Inventory only: no acquisition."""
        prepared = set()
        for lot in plan["secop1_lots"]:
            source = lot["source_run"]
            if source not in prepared:
                self._step(
                    record,
                    "cola_secop1",
                    python(
                        "eureka_nacional_candidate_queue.py",
                        source,
                        "--recent-days",
                        self._recent_days(source),
                    ),
                )
                prepared.add(source)
            try:
                expected, _ = runner.secop1_recovery_digest(
                    self.root / source, lot["constancias"], from_queue=True, root=self.root
                )
            except (ValueError, KeyError, OSError) as error:
                # The run's candidate queue does not admit this lot (stale window, already
                # inventoried): recorded and skipped, the rest of the set goes on.
                record.setdefault("secop1_skipped", []).append(
                    {
                        "source_run": source,
                        "constancias": lot["constancias"],
                        "reason": str(error)[:160],
                    }
                )
                self._save(record)
                continue
            flags = [a for c in lot["constancias"] for a in ("--secop1-constancia", c)]
            code = self._step(
                record,
                "inventario_secop1",
                python(
                    "eureka_nacional_en01.py",
                    "--secop1-inventory-from",
                    source,
                    "--secop1-from-queue",
                    *flags,
                    "--secop1-expect-sha256",
                    expected,
                ),
                accept=(0, 2),
            )
            if code == 2:  # stopped by session or budget: safe pause, never retried
                raise PausedError("inventario_secop1_detenido_por_sesion_o_presupuesto")
        self._step(record, "panel", action=self._refresh_detail)

    def _batch(self, record, items, suffix):
        groups = {}
        for item in items:
            if item["stage"] == "inventario":
                groups.setdefault(item["source_run"], []).append(item["key"])
        for index, (source, keys) in enumerate(sorted(groups.items())):
            days = self._recent_days(source)
            if not (self.root / source / f"window_reevaluation_{days}d.json").is_file():
                self._step(
                    record,
                    "reevaluacion",
                    python("eureka_nacional_window_reevaluation.py", source, "--recent-days", days),
                )
            group_suffix = f"{suffix}i{index}"
            identities = [a for key in keys for a in ("--identity", key)]
            self._step(
                record,
                "inventario_plan",
                python(
                    "eureka_nacional_inventory_batch.py",
                    "plan",
                    source,
                    "--recent-days",
                    days,
                    *identities,
                    "--suffix",
                    group_suffix,
                ),
            )
            target = f"{inventory_batch.PREFIX}{source[5:]}_{group_suffix}"
            expected = panel_module.read_json(self.root / target / inventory_batch.PLAN_FILE, {})[
                "batch_sha256"
            ]
            # Revalidation before every inventory: the passive preflight (no feed request).
            self._step(
                record,
                "inventario_preflight",
                python("eureka_nacional_inventory_batch.py", "preflight", target),
                accept=(0, 1),
            )
            ok, why = inventory_batch.preflight_ok(self.root / target)
            if not ok:
                raise PausedError(f"sesion_requiere_intervencion:{why}")
            self._step(
                record,
                "inventario",
                python(
                    "eureka_nacional_inventory_batch.py", "run", target, "--expect-sha256", expected
                ),
            )
            stop = (
                panel_module.read_json(self.root / target / "inventory_summary.json", {}) or {}
            ).get("stop_reason")
            if stop in {"session_expired", "invalid_tab"}:
                self._step(record, "panel", action=self._refresh_detail)
                raise PausedError(f"sesion_requiere_intervencion:{stop}")
            record.setdefault("inventory_runs", []).append(target)
        if groups:
            self._step(record, "panel", action=self._refresh_detail)
        for index, (run, ids, expected) in enumerate(self._reading_lots(items)):
            # Held governing PDFs read again with the current policy: plan + analysis only.
            target_suffix = f"{suffix}r{index}"
            self._targeted_plan(record, run, ids, expected, target_suffix)
            self._analyze(record, f"{targeted.TARGET_PREFIX}{run[5:]}_{target_suffix}", expected)
        documents = self._governing_lots(items)
        record.setdefault("document_lots", []).extend(
            {"run": run, "documents": len(ids)} for run, ids, _ in documents
        )
        for index, (run, ids, expected) in enumerate(documents):
            target_suffix = f"{suffix}d{index}"
            self._targeted_plan(record, run, ids, expected, target_suffix)
            target = f"{targeted.TARGET_PREFIX}{run[5:]}_{target_suffix}"
            self._step(
                record,
                "descarga",
                python(
                    "eureka_nacional_targeted_documents.py",
                    "acquire-secop2",
                    target,
                    "--expect-sha256",
                    expected,
                ),
            )
            self._analyze(record, target, expected)

    def _targeted_plan(self, record, run, ids, expected, target_suffix):
        docs = [a for doc in ids for a in ("--document", doc)]
        self._step(
            record,
            "rectores_plan",
            python(
                "eureka_nacional_targeted_documents.py",
                "plan",
                run,
                *docs,
                "--expect-sha256",
                expected,
                "--target-suffix",
                target_suffix,
            ),
        )

    def _analyze(self, record, target, expected):
        self._step(
            record,
            "analisis",
            python(
                "eureka_nacional_targeted_documents.py",
                "analyze",
                target,
                "--expect-sha256",
                expected,
                "--tesseract",
                TESSERACT,
            ),
        )

    def _reading_lots(self, items):
        """Held governing PDFs to read again, grouped by a run whose receipts reach them."""
        wanted = {i["key"] for i in items if i.get("stage") == "lectura"}
        if not wanted:
            return []
        groups = {}
        for record in self.consolidate()["records"]:
            if record["key"] not in wanted or not rereadable(record):
                continue
            doc = held_rector(record)
            key = f"{doc['document_id']}:pdf"
            for entry in reversed(record["runs"]):
                run = self.root / entry["run"]
                if not receipt_reachable(self.root, run, key):
                    continue
                try:
                    targeted.preview_plan(run, [str(doc["document_id"])])
                except (ValueError, KeyError, TypeError, OSError):
                    continue
                groups.setdefault(entry["run"], []).append(str(doc["document_id"]))
                break
        lots = []
        for run, ids in groups.items():
            _, expected, *_ = targeted.preview_plan(self.root / run, ids[:MAX_PROCESSES])
            lots.append((run, ids[:MAX_PROCESSES], expected))
        return lots

    # ------------------------------------------------------------ attached governing PDF

    def attach_manual(self, key, payload):
        """Register a governing PDF the operator obtained (inaccessible, heavy or SECOP I) and
        analyse it at once with the same reader. Offline: no provider request."""
        records = {
            r["key"]: r
            for r in (
                panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {}) or {}
            ).get("records", [])
        }
        record = records.get(str(key or ""))
        if record is None:
            return {"started": False, "reason": "proceso_no_encontrado"}
        source = record.get("source")
        if source not in MANUAL_MAX_BYTES:
            return {"started": False, "reason": "fuente_no_secop"}
        if not payload or not payload.startswith(b"%PDF-"):
            return {"started": False, "reason": "no_es_un_pdf"}
        if len(payload) > MANUAL_MAX_BYTES[source]:
            return {"started": False, "reason": "supera_el_tamano_maximo"}
        if b"%%EOF" not in payload[-2048:]:
            # Same rule as the binary storage: a truncated download is never analysed.
            return {"started": False, "reason": "pdf_incompleto"}
        located = self._attachable_document(record)
        if located is None:
            return {"started": False, "reason": "sin_rector_inventariado"}
        run, doc = located
        with self.lock:
            if self._busy():
                return {"started": False, "reason": "corrida_activa"}
            self.dir.mkdir(parents=True, exist_ok=True)
            try:
                with self._lock_path().open("x", encoding="utf-8") as handle:
                    handle.write(now_iso())
            except FileExistsError:
                return {"started": False, "reason": "corrida_activa"}
            flow_id = datetime.now(BOGOTA).strftime("%Y%m%dT%H%M%S")
            item = summary(record, stage="manual", source_run=run, batch=1)
            flow = {
                "flow_id": flow_id,
                "status": "ejecutando",
                "started_at": now_iso(),
                "plan": {"scope": "manual", "items": [item], "batches": 1, "secop1_lots": []},
                "steps": [],
            }
            self.active = flow
            self._save(flow)
        threading.Thread(
            target=self._run_manual, args=(flow, run, doc, payload), daemon=True
        ).start()
        return {"started": True, "flow_id": flow_id}

    def _attachable_document(self, record):
        consolidated = {r["key"]: r for r in self.consolidate()["records"]}
        current = consolidated.get(record["key"]) or record
        rectors = [
            d
            for d in current.get("documents") or []
            if (d.get("role") == "primary" or d.get("role_hint") == "primary")
            and d.get("extension") in (None, "pdf")
        ]
        rectors.sort(key=lambda d: d.get("role") != "primary")
        for doc in rectors:
            for entry in reversed(current.get("runs") or []):
                try:
                    targeted.preview_plan(self.root / entry["run"], [str(doc["document_id"])])
                except (ValueError, KeyError, TypeError, OSError):
                    continue
                return entry["run"], doc
        return None

    def _run_manual(self, flow, run, doc, payload):
        try:
            suffix = "m" + flow["flow_id"][2:8] + flow["flow_id"][9:15]
            target_name = f"{targeted.TARGET_PREFIX}{run[5:]}_{suffix}"
            holder = {}

            def register():
                try:
                    holder["expected"] = register_manual_document(
                        self.root, run, target_name, str(doc["document_id"]), payload
                    )
                except Exception as error:
                    flow["manual_rejection"] = getattr(error, "code", None) or type(error).__name__
                    raise
                return "documento registrado"

            self._step(flow, "manual", action=register)
            self._analyze(flow, target_name, holder["expected"])
            flow["status"] = "finalizada"
        except StepFailedError as failed:
            flow.update(status="detenida", failed_step=failed.name)
        except Exception as error:
            flow.update(status="detenida", error=type(error).__name__)
        finally:
            try:
                self.refresh()
                flow["outcomes"] = self._outcomes(flow["plan"]["items"])
                flow["panel_refreshed"] = True
            except Exception as error:
                flow["refresh_error"] = type(error).__name__
            flow["unresolved"] = self._unresolved(flow)
            flow["finished_at"] = now_iso()
            self._save(flow)
            with self.lock:
                self.active = None
                self.cancel_requested = False
                self.stop_after_batch = False
                self._lock_path().unlink(missing_ok=True)

    def _recent_days(self, source):
        data = panel_module.read_json(self.root / source / "processes.json", {}) or {}
        return int(data.get("recent_days") or 3)

    def _refresh_detail(self):
        self.refresh()
        return "panel regenerado"

    def _governing_lots(self, items):
        """Governing documents of the planned processes, grouped by the run that holds their
        inventory (computed after a fresh offline consolidation)."""
        wanted = {i["key"] for i in items}
        groups = {}
        for record in self.consolidate()["records"]:
            if record["key"] not in wanted or record.get("inventory") != "complete":
                continue
            if record.get("analysis"):
                continue
            doc, _ = next_lot.governing_candidate(record)
            if doc is None:
                continue
            for entry in reversed(record["runs"]):
                try:
                    targeted.preview_plan(self.root / entry["run"], [doc["document_id"]])
                except (ValueError, KeyError, TypeError, OSError):
                    continue
                groups.setdefault(entry["run"], []).append(str(doc["document_id"]))
                break
        lots = []
        for run, ids in groups.items():
            ids = ids[:MAX_PROCESSES]
            _, expected, *_ = targeted.preview_plan(self.root / run, ids)
            lots.append((run, ids, expected))
        return lots

    def _outcomes(self, items):
        records = {
            r["key"]: r
            for r in (
                panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {}) or {}
            ).get("records", [])
        }
        rows = []
        for item in items:
            record = records.get(item["key"]) or {}
            rows.append(
                {
                    "key": item["key"],
                    "group": record.get("group"),
                    "documents_status": record.get("documents_status"),
                    "pending_reason": record.get("pending_reason"),
                    "batch": item.get("batch"),
                    "stage": item.get("stage"),
                }
            )
        return rows

    def _refresh_panel(self):
        panel = panel_module.consolidate(self.root, now=datetime.now(BOGOTA))
        panel_module.write_panel(self.root, panel)

    # ------------------------------------------------------------ helpers

    def _lock_path(self):
        return self.root / panel_module.PANEL_DIR / ui_run.LOCK_FILE

    def _save(self, record):
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{record['flow_id']}.json"
        temp = self.dir / f".{record['flow_id']}.tmp"
        temp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, path)

    def status(self):
        with self.lock:
            if self.active is not None:
                return {"active": True, "flow": json.loads(json.dumps(self.active))}
        files = sorted(self.dir.glob("[0-9]*.json")) if self.dir.exists() else []
        last = panel_module.read_json(files[-1], None) if files else None
        return {"active": False, "flow": presented(last)}


class StepFailedError(Exception):
    def __init__(self, name):
        super().__init__(name)
        self.name = name


class CancelledError(Exception):
    """The operator cancelled: stop between steps, keep everything already recorded."""


class StoppedAfterBatchError(Exception):
    """The operator asked to stop once the current batch was complete, and it was."""


def stopped_after_batch(record):
    """Whether a stored record is the requested stop after a complete batch. Flows stored
    before this status existed say «cancelada»; they are read, never rewritten."""
    if record.get("status") == "detenida_por_solicitud":
        return True
    return (
        record.get("status") == "cancelada"
        and bool(record.get("stop_after_batch_requested_at"))
        and not record.get("cancel_requested_at")
        and bool(record.get("batch_results"))
        and all(s.get("status") == "ok" for s in record.get("steps") or [])
    )


def presented(record):
    """Copy of a flow record as the interface shows it (the stored file is untouched)."""
    if not record or not stopped_after_batch(record):
        return record
    shown = dict(record)
    shown.update(
        status="detenida_por_solicitud",
        stop_reason="solicitud_del_operador_tras_completar_el_lote",
        completed_batches=[b["batch"] for b in record["batch_results"]],
    )
    if record.get("status") != shown["status"]:
        shown["stored_status"] = record["status"]
    return shown


def receipt_reachable(root, run, key):
    """Whether the targeted analysis started from ``run`` will find the receipt of ``key``."""
    if key in reader.load_receipts(run):
        return True
    # The analysis also finds a DocumentId held by any other stored run (verified by hash).
    return any(key in reader.load_receipts(path) for path in root.glob("en01-*") if path.is_dir())


def register_manual_document(root, run, target_name, document_id, payload):
    """Plan a one-document targeted lot and store the operator's PDF as its held binary.

    The bytes are validated (PDF signature, size) and kept by SHA-256 like any download; the
    provenance file records that the operator provided them. Returns the plan digest."""
    import eureka_nacional_en01 as en01

    source = root / run
    items, expected, *_ = targeted.preview_plan(source, [document_id])
    item = items[0]
    limit = MANUAL_MAX_BYTES[item["source"]]
    if len(payload) > limit:
        raise ValueError("Documento por encima del tamano maximo.")
    target = root / target_name
    # The exceptional 11-16 MiB ceiling is only requested when the attached file needs it.
    max_bytes = (
        {document_id: limit}
        if item["source"] == "secop2" and len(payload) > targeted.DEFAULT_MAX_BYTES
        else None
    )
    if max_bytes:
        items, expected, *_ = targeted.preview_plan(
            source, [document_id], max_bytes_by_document=max_bytes
        )
    targeted.build_plan(
        source,
        target,
        [document_id],
        expected,
        max_bytes_by_document=max_bytes,
        secop1_queue=False,
    )
    storage = en01.spike.LocalBinaryStorage(target / "binaries")
    state = en01.DownloadState(target, storage)
    document = en01.spike.SpikeDocument(item["name"], "pdf", item["locator"], document_id)
    stored = storage.store(
        (payload,),
        original_name="document.pdf",
        content_type="application/pdf",
        expected_size=len(payload),
        max_bytes=limit,
    )
    en01.verify_document_type(storage, stored, document, limit)
    state.remember(document, stored)
    targeted.write_json(
        target / "manual_provenance.json",
        {
            "provided_by": "operador",
            "registered_at": now_iso(),
            "document_id": document_id,
            "sha256": stored.sha256,
            "bytes": stored.observed_size,
            "network_requests": 0,
        },
    )
    return expected


class PausedError(Exception):
    """A safe pause: the session needs the operator; nothing is retried automatically."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason
