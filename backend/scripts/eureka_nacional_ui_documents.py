"""Document analysis of the latest run's new eligible processes, from the local interface.

Discovery -> commercial filter -> inventory -> governing-document acquisition -> analysis ->
finding -> human review. This module only chains the EXISTING validated commands with fixed
arguments; the browser sends nothing but a single-use confirmation bound to the plan it was
shown. One flow at a time, sharing the national lock with the search (never both at once).

Scope and limits (unchanged from the existing stages):

* SECOP II only. SECOP I acquisition needs the operator's manual login in a disposable
  context, so SECOP I processes are listed as pending with that reason.
* At most ``MAX_PROCESSES`` processes per flow, operational budget (< configured limit),
  open first and closest deadline first; human-reviewed or already analysed processes and
  closings within 6 h are left out with their reason.
* Inventory: ``eureka_nacional_inventory_batch`` (passive preflight, 1 + 2 credits per process
  expected, hard limit 30 credits / 360 s). Acquisition: ``eureka_nacional_targeted_documents``
  (direct GET, Edge only after HTTP 403, 10 MiB / 12 s per document, no retry, one attempt per
  document ever). Analysis: local OCR with the shared reader (12 pages per governing document
  plus one progressive extension, 60 pages / 360 s per run).

Credits are internal processing-control units. Nothing is retried automatically; a failed
step stops the flow and keeps its result. Documents already held or attempted are never
downloaded again, so a later flow resumes only what is still pending.
"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import eureka_nacional_inventory_batch as inventory_batch
import eureka_nacional_next_lot as next_lot
import eureka_nacional_panel as panel_module
import eureka_nacional_targeted_documents as targeted
import eureka_nacional_ui_run as ui_run
from eureka_nacional_budget import OVER_LIMIT
from licitaciones_freshness import BOGOTA

FLOWS_DIR = "ui_document_flows"
MAX_PROCESSES = 8
MIN_LEAD = timedelta(hours=6)
CONFIRMATION_SECONDS = 600
SCRIPTS = Path(__file__).resolve().parent
TESSERACT = os.environ.get("EUREKA_TESSERACT", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
STEP_TIMEOUTS = {
    "reevaluacion": 180,
    "inventario_plan": 120,
    "inventario_preflight": 180,
    "inventario": 480,
    "rectores_plan": 120,
    "descarga": 420,
    "analisis": 600,
}
LABELS = {
    "reevaluacion": "Preparar la ventana de la corrida (sin conexión)",
    "inventario_plan": "Planear el inventario de documentos",
    "inventario_preflight": "Comprobar la sesión antes del inventario (pasiva)",
    "inventario": "Inventariar documentos en Licitaciones.info",
    "panel": "Actualizar el panel (sin conexión)",
    "rectores_plan": "Planear la descarga de documentos rectores",
    "descarga": "Descargar documentos rectores desde SECOP II",
    "analisis": "Analizar los documentos rectores (OCR local)",
}


def now_iso():
    return datetime.now(BOGOTA).isoformat(timespec="seconds")


def python(script, *args):
    return [sys.executable, str(SCRIPTS / script), *map(str, args)]


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def exclusion(record, now):
    """Why a new process does not enter the flow, or None."""
    human = record.get("human") or {}
    deadline = panel_module.parse_deadline(record.get("deadline_at"))
    if (record.get("budget") or {}).get("status") == OVER_LIMIT:
        return "cuantia_igual_o_superior_al_limite"
    if human.get("reviewed"):
        return "revision_humana_registrada"
    if record.get("analysis") and record.get("pending_reason") != "lectura_parcial":
        return "evidencia_documental_ya_disponible"
    if record.get("validity") == "closed":
        return "cerrado"
    if deadline is not None and deadline - now < MIN_LEAD:
        return "cierre_inminente"
    if record.get("source") == "secop1":
        return "secop1_requiere_adquisicion_asistida"
    if record.get("source") != "secop2":
        return "fuente_no_secop"
    return None


def stage(record):
    """Next step a SECOP II process needs, or (None, reason it cannot advance)."""
    if record.get("analysis"):
        return None, "lectura_parcial_sin_mas_documentos"
    if record.get("inventory") != "complete":
        return "inventario", None
    doc, reason = next_lot.governing_candidate(record)
    if doc is not None:
        return "rector", None
    if reason == "rector_ya_descargado":
        return None, "analisis_pendiente_sin_plan"
    return None, {
        "intento_ya_consumido": "documento_inaccesible",
        "bloqueado_por_tamano": "bloqueado_por_tamano",
        "sin_rector_identificado": "sin_rector_identificado",
    }.get(reason, reason)


def order(record):
    deadline = record.get("deadline_at") or "9999"
    return (record.get("validity") != "open", deadline, record["key"])


def build_plan(panel, now):
    latest = panel.get("latest_discovery") or {}
    keys = set(latest.get("new_candidates") or [])
    records = sorted((r for r in panel["records"] if r["key"] in keys), key=order)
    included, excluded = [], []
    for record in records:
        summary = {
            "key": record["key"],
            "entity_name": record.get("entity_name"),
            "object": (record.get("object") or "")[:160],
            "department": record.get("department"),
            "amount_cop": (record.get("budget") or {}).get("amount_cop"),
            "deadline_at": record.get("deadline_at"),
            "validity": record.get("validity"),
            "documents_status": record.get("documents_status"),
        }
        reason = exclusion(record, now)
        if reason is None:
            step, reason = stage(record)
            if step is not None and len(included) >= MAX_PROCESSES:
                reason = "limite_operativo_del_lote"
            elif step is not None:
                included.append({**summary, "stage": step})
                continue
        excluded.append({**summary, "reason": reason})
    plan = {
        "source_run": latest.get("run"),
        "items": included,
        "excluded": excluded,
        "limits": {
            "processes": MAX_PROCESSES,
            "inventory_credits": inventory_batch.CREDIT_LIMIT,
            "inventory_seconds": inventory_batch.DURATION_SECONDS,
            "document_max_mib": targeted.DEFAULT_MAX_BYTES // (1024 * 1024),
            "document_seconds": 12,
            "ocr_pages_per_governing_document": 12,
            "ocr_extension_pages": 12,
            "ocr_run_pages": 60,
            "ocr_run_seconds": 360,
            "retries": 0,
        },
        "needs_session": any(i["stage"] == "inventario" for i in included),
    }
    plan["plan_sha256"] = digest(
        {"run": plan["source_run"], "items": [(i["key"], i["stage"]) for i in included]}
    )
    return plan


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

    # ------------------------------------------------------------ plan and confirmation

    def plan(self):
        panel = panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {})
        return build_plan(panel or {"records": []}, self.now())

    def _busy(self):
        return self.active is not None or self._lock_path().exists()

    def readiness(self):
        plan = self.plan()
        payload = {"plan": plan, "busy": self._busy(), "ready": False, "checks": []}
        if payload["busy"] or not plan["items"]:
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
                self.confirmations = {token: (self.clock.time(), plan["plan_sha256"])}
            payload["confirmation_id"] = token
        return payload

    def start(self, confirmation_id):
        with self.lock:
            issued = self.confirmations.pop(str(confirmation_id or ""), None)
            if issued is None or self.clock.time() - issued[0] > CONFIRMATION_SECONDS:
                return {"started": False, "reason": "confirmacion_invalida_o_vencida"}
            plan = self.plan()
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

    def _step(self, record, name, argv=None, action=None):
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
                ok = code == 0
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

    def _run(self, record):
        plan = record["plan"]
        source = plan["source_run"]
        suffix = "ui" + record["flow_id"][2:8] + record["flow_id"][9:13]
        try:
            inventory = [i["key"] for i in plan["items"] if i["stage"] == "inventario"]
            if inventory:
                days = self._recent_days(source)
                if not (self.root / source / f"window_reevaluation_{days}d.json").is_file():
                    self._step(
                        record,
                        "reevaluacion",
                        python(
                            "eureka_nacional_window_reevaluation.py", source, "--recent-days", days
                        ),
                    )
                identities = [a for key in inventory for a in ("--identity", key)]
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
                        suffix,
                    ),
                )
                target = f"{inventory_batch.PREFIX}{source[5:]}_{suffix}"
                expected = panel_module.read_json(
                    self.root / target / inventory_batch.PLAN_FILE, {}
                )["batch_sha256"]
                self._step(
                    record,
                    "inventario_preflight",
                    python("eureka_nacional_inventory_batch.py", "preflight", target),
                )
                self._step(
                    record,
                    "inventario",
                    python(
                        "eureka_nacional_inventory_batch.py",
                        "run",
                        target,
                        "--expect-sha256",
                        expected,
                    ),
                )
                record["inventory_run"] = target
                self._step(record, "panel", action=self._refresh_detail)
            documents = self._governing_lots(plan)
            record["document_lots"] = [
                {"run": run, "documents": len(ids)} for run, ids, _ in documents
            ]
            for index, (run, ids, expected) in enumerate(documents):
                target_suffix = f"{suffix}d{index}"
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
            record["status"] = "finalizada"
        except StepFailedError as failed:
            record.update(status="detenida", failed_step=failed.name)
        except Exception as error:
            record.update(status="detenida", error=type(error).__name__)
        finally:
            try:
                self.refresh()
                record["outcomes"] = self._outcomes(plan)
                record["panel_refreshed"] = True
            except Exception as error:
                record["refresh_error"] = type(error).__name__
            record["finished_at"] = now_iso()
            self._save(record)
            with self.lock:
                self.active = None
                self._lock_path().unlink(missing_ok=True)

    def _recent_days(self, source):
        data = panel_module.read_json(self.root / source / "processes.json", {}) or {}
        return int(data.get("recent_days") or 3)

    def _refresh_detail(self):
        self.refresh()
        return "panel regenerado"

    def _governing_lots(self, plan):
        """Governing documents of the planned processes, grouped by the run that holds their
        inventory (computed after a fresh offline consolidation)."""
        wanted = {i["key"] for i in plan["items"]}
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

    def _outcomes(self, plan):
        records = {
            r["key"]: r
            for r in (
                panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {}) or {}
            ).get("records", [])
        }
        rows = []
        for item in plan["items"]:
            record = records.get(item["key"]) or {}
            rows.append(
                {
                    "key": item["key"],
                    "group": record.get("group"),
                    "documents_status": record.get("documents_status"),
                    "pending_reason": record.get("pending_reason"),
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
        return {"active": False, "flow": last}


class StepFailedError(Exception):
    def __init__(self, name):
        super().__init__(name)
        self.name = name
