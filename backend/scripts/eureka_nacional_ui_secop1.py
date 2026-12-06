"""Assisted SECOP I acquisition from the local interface (the existing worker, unchanged).

``eureka_nacional_secop1_acquire.py <run>`` opens a disposable context of the dedicated Edge,
waits for the operator's manual login, runs the passive preflight, waits for a confirmation
that must contain the queue's batch digest, then sends at most one POST per queued document
(maximum five, bounded size and time, stop after two consecutive failures). Until now the
operator created the flag files by hand; this module only writes those same flags when the
operator presses the matching button, and checks server side that the digest confirmed is the
one shown. It never logs in, never bypasses the preflight and never retries.

After the worker ends, documents that were stored are analysed offline with the existing
stage 3 (``eureka_nacional_secop1_flow.py``) and the panel is rebuilt. One operation at a time,
sharing the national lock with the search and the document flows.
"""

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import eureka_nacional_panel as panel_module
import eureka_nacional_secop1_acquire as acquire
import eureka_nacional_secop1_flow as secop1
import eureka_nacional_ui_run as ui_run
from eureka_nacional_cdp_stream import DOCUMENT_BYTES
from licitaciones_freshness import BOGOTA

SCRIPTS = Path(__file__).resolve().parent
ASSIST_DIR = "ui_secop1_assist"
CONFIRMATION_SECONDS = 600
TESSERACT = os.environ.get("EUREKA_TESSERACT", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
STAGES = {
    "start": "Abriendo la ventana desechable del Edge dedicado",
    "awaiting_manual_login": "Esperando su inicio de sesión manual",
    "preflight_done": "Comprobación pasiva terminada",
    "awaiting_batch_confirmation": "Esperando su confirmación del lote",
    "batch": "Adquiriendo documentos (un envío por documento)",
    "batch_done": "Lote terminado",
    "aborted": "Cancelado antes de enviar",
    "manual_login_stopped": "Detenido por usted antes de enviar",
}


def now_iso():
    return datetime.now(BOGOTA).isoformat(timespec="seconds")


def python(script, *args):
    return [sys.executable, str(SCRIPTS / script), *map(str, args)]


def queue_preview(root, run_dir, records):
    """Pending documents of one acquisition queue (recorded attempts are never repeated)."""
    queue = secop1.load_queue(run_dir)
    items, recorded = acquire.plan_batch(queue, run_dir)
    rows = []
    for item in items:
        key = f"secop1:{item['constancia']}"
        record = records.get(key) or {}
        rows.append(
            {
                "key": key,
                "constancia": item["constancia"],
                "document": item.get("name"),
                "displayed_size": item.get("displayed_size"),
                "entity_name": record.get("entity_name"),
                "deadline_at": record.get("deadline_at"),
                "validity": record.get("validity"),
                "commercial_priority": (record.get("commercial") or {}).get("priority"),
                "human_reviewed": bool((record.get("human") or {}).get("reviewed")),
                "budget_status": (record.get("budget") or {}).get("status"),
            }
        )
    return {
        "run": run_dir.name,
        "batch_sha256": queue["batch_sha256"],
        "documents": rows,
        "already_attempted": recorded,
        "limits": {
            "documents": len(rows),
            "posts_per_document": 1,
            "max_mib": DOCUMENT_BYTES // (1024 * 1024),
            "seconds_per_document": 12,
            "stop_after_consecutive_failures": acquire.CONSECUTIVE_FAILURE_LIMIT,
            "login_wait_minutes": 30,
            "confirmation_wait_minutes": acquire.CONFIRMATION_WAIT_SECONDS // 60,
            "retries": 0,
        },
    }


def queue_order(preview):
    """Open processes with time to bid first: earliest deadline, then priority A."""
    open_rows = [
        r for r in preview["documents"] if r["validity"] == "open" and not r["human_reviewed"]
    ]
    deadline = min((r["deadline_at"] or "9999" for r in open_rows), default="9999")
    best = min(({"A": 0, "B": 1}.get(r["commercial_priority"], 2) for r in open_rows), default=3)
    return (not open_rows, deadline, best, preview["run"])


class Secop1Assist:
    def __init__(self, root, *, spawn=subprocess.Popen, execute=None, refresh=None, clock=time):
        self.root = Path(root)
        self.dir = self.root / panel_module.PANEL_DIR / ASSIST_DIR
        self.spawn = spawn
        self.execute = execute or self._execute
        self.refresh = refresh or self._refresh_panel
        self.clock = clock
        self.lock = threading.Lock()
        self.confirmations = {}
        self.active = None

    # ------------------------------------------------------------ queues

    def _records(self):
        panel = panel_module.read_json(self.root / panel_module.PANEL_DIR / "panel.json", {})
        return {r["key"]: r for r in (panel or {}).get("records", [])}

    def queues(self):
        records = self._records()
        previews = []
        for path in sorted(self.root.glob(f"en01-*/{secop1.QUEUE_FILE}")):
            try:
                preview = queue_preview(self.root, path.parent, records)
            except (OSError, ValueError, KeyError):
                continue
            if preview["documents"]:
                previews.append(preview)
        return sorted(previews, key=queue_order)

    def _busy(self):
        return self.active is not None or self._lock_path().exists()

    def readiness(self, run):
        """Preview of one queue and a single-use confirmation bound to its digest."""
        preview = next((q for q in self.queues() if q["run"] == run), None)
        if preview is None:
            return {
                "ready": False,
                "reason": "cola_sin_documentos_pendientes",
                "busy": self._busy(),
            }
        payload = {"ready": not self._busy(), "busy": self._busy(), "queue": preview}
        if payload["ready"]:
            token = secrets.token_urlsafe(18)
            with self.lock:
                self.confirmations = {token: (self.clock.time(), run, preview["batch_sha256"])}
            payload["confirmation_id"] = token
        return payload

    # ------------------------------------------------------------ start and operator flags

    def start(self, confirmation_id):
        with self.lock:
            issued = self.confirmations.pop(str(confirmation_id or ""), None)
            if issued is None or self.clock.time() - issued[0] > CONFIRMATION_SECONDS:
                return {"started": False, "reason": "confirmacion_invalida_o_vencida"}
            _, run, digest = issued
            preview = next((q for q in self.queues() if q["run"] == run), None)
            if preview is None or preview["batch_sha256"] != digest:
                return {"started": False, "reason": "la_cola_cambio_vuelva_a_revisarla"}
            if self._busy():
                return {"started": False, "reason": "corrida_activa"}
            self.dir.mkdir(parents=True, exist_ok=True)
            try:
                with self._lock_path().open("x", encoding="utf-8") as handle:
                    handle.write(now_iso())
            except FileExistsError:
                return {"started": False, "reason": "corrida_activa"}
            session_id = datetime.now(BOGOTA).strftime("%Y%m%dT%H%M%S")
            record = {
                "session_id": session_id,
                "run": run,
                "batch_sha256": digest,
                "documents": preview["documents"],
                "status": "ejecutando",
                "started_at": now_iso(),
            }
            self.active = record
            self._save(record)
        threading.Thread(target=self._run, args=(record,), daemon=True).start()
        return {"started": True, "session_id": session_id}

    def _work(self):
        return self.root / self.active["run"] / acquire.WORKDIR

    def _stage(self):
        if self.active is None:
            return None
        trace = panel_module.read_json(self._work() / "result.json", {}) or {}
        return trace.get("stage")

    def operator_ready(self):
        """The operator says the manual login is done; the worker then runs its preflight."""
        with self.lock:
            if self.active is None or self._stage() != "awaiting_manual_login":
                return {"accepted": False, "reason": "no_espera_inicio_de_sesion"}
            (self._work() / "operator-ready.flag").write_text(now_iso(), encoding="utf-8")
            return {"accepted": True}

    def confirm(self, batch_sha256):
        """Writes the confirmation only with the digest that was shown for this batch."""
        with self.lock:
            if self.active is None or self._stage() != "awaiting_batch_confirmation":
                return {"accepted": False, "reason": "no_espera_confirmacion"}
            if str(batch_sha256 or "") != self.active["batch_sha256"]:
                return {"accepted": False, "reason": "hash_distinto_al_mostrado"}
            (self._work() / "confirmed-batch.flag").write_text(
                self.active["batch_sha256"], encoding="utf-8"
            )
            return {"accepted": True}

    def stop(self):
        with self.lock:
            if self.active is None:
                return {"accepted": False, "reason": "sin_adquisicion_activa"}
            (self._work() / "stop.flag").write_text(now_iso(), encoding="utf-8")
            return {"accepted": True}

    # ------------------------------------------------------------ worker and analysis

    def _run(self, record):
        try:
            process = self.spawn(
                python("eureka_nacional_secop1_acquire.py", record["run"]),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(SCRIPTS.parent),
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )
            record["exit_code"] = process.wait()
            trace = (
                panel_module.read_json(
                    self.root / record["run"] / acquire.WORKDIR / "result.json", {}
                )
                or {}
            )
            items = (trace.get("batch") or {}).get("items", [])
            record.update(
                final_stage=trace.get("stage"),
                reason=trace.get("reason"),
                posts_forwarded=trace.get("posts_forwarded", 0),
                outcomes=[
                    {
                        # document_id is «secop1:<constancia>:<digest>»
                        "constancia": str(i.get("document_id", "")).split(":")[1]
                        if str(i.get("document_id", "")).count(":") >= 2
                        else None,
                        "outcome": i.get("outcome"),
                        "reason": i.get("reason") or i.get("error_code"),
                    }
                    for i in items
                ],
            )
            stored = [i["constancia"] for i in record["outcomes"] if i["outcome"] == "stored"]
            if stored:
                record["analysis"] = "ejecutando"
                self._save(record)
                code = self.execute(
                    python(
                        "eureka_nacional_secop1_flow.py",
                        record["run"],
                        *[a for c in stored for a in ("--only-constancia", c)],
                        "--tesseract",
                        TESSERACT,
                    ),
                    secop1.RUN_OCR_SECONDS + 300,
                )
                record["analysis"] = "terminado" if code == 0 else f"fallido:{code}"
            record["status"] = "finalizada"
        except Exception as error:
            record.update(status="detenida", error=type(error).__name__)
        finally:
            try:
                self.refresh()
                record["panel_refreshed"] = True
            except Exception as error:
                record["refresh_error"] = type(error).__name__
            record["finished_at"] = now_iso()
            self._save(record)
            with self.lock:
                self.active = None
                self._lock_path().unlink(missing_ok=True)

    @staticmethod
    def _execute(argv, timeout):
        return subprocess.run(  # noqa: S603 - fixed local script, no browser input
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            cwd=str(SCRIPTS.parent),
        ).returncode

    def _refresh_panel(self):
        panel = panel_module.consolidate(self.root, now=datetime.now(BOGOTA))
        panel_module.write_panel(self.root, panel)

    # ------------------------------------------------------------ status

    def _lock_path(self):
        return self.root / panel_module.PANEL_DIR / ui_run.LOCK_FILE

    def _save(self, record):
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{record['session_id']}.json"
        temp = self.dir / f".{record['session_id']}.tmp"
        temp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, path)

    def status(self):
        with self.lock:
            active = json.loads(json.dumps(self.active)) if self.active else None
        if active:
            stage = self._stage()
            active.update(stage=stage, stage_label=STAGES.get(stage, stage))
        files = sorted(self.dir.glob("[0-9]*.json")) if self.dir.exists() else []
        last = panel_module.read_json(files[-1], None) if files and not active else None
        return {"active": bool(active), "session": active or last, "queues": self.queues()}
