"""Assisted SECOP I acquisition from the interface, simulated: no browser, no POST."""

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_panel as panel
import eureka_nacional_secop1_acquire as acquire
import eureka_nacional_secop1_flow as secop1
import eureka_nacional_ui_run as ui_run
import eureka_nacional_ui_secop1 as assist

RUN = "en01-secop1inv_new_q1"


def queue_run(root, constancias, run=RUN):
    output = root / run
    output.mkdir(parents=True)
    items = [
        {
            "process_reference": f"ref:{c}",
            "constancia": c,
            "document_id": f"secop1:{c}:{'a' * 64}",
            "name": "Invitación",
            "extension": "pdf",
            "relative_path": f"/2026/INVMC/{c}.pdf",
            "displayed_size": "400 KB",
        }
        for c in constancias
    ]
    return secop1.write_queue(output, items, run)


def write_panel(root, records):
    path = root / panel.PANEL_DIR / "panel.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"records": records}), encoding="utf-8")


def record(constancia, *, deadline="2026-12-03T08:30:00-05:00", priority="A", reviewed=False):
    return {
        "key": f"secop1:{constancia}",
        "entity_name": "Personería",
        "deadline_at": deadline,
        "validity": "open",
        "commercial": {"priority": priority},
        "human": {"reviewed": reviewed},
        "budget": {"status": "eligible"},
    }


class FakeWorker:
    """Imitates the existing worker: it waits for the very flags the interface writes."""

    def __init__(self, run_dir, *, store=True):
        self.work = run_dir / acquire.WORKDIR
        self.work.mkdir(exist_ok=True)
        self.store, self.stages, self.code = store, [], None
        self.thread = threading.Thread(target=self._play, daemon=True)
        self.thread.start()

    def _trace(self, **values):
        self.stages.append(values["stage"])
        (self.work / "result.json").write_text(json.dumps(values), encoding="utf-8")

    def _wait(self, name, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if (self.work / "stop.flag").is_file():
                return "stop"
            if (self.work / name).is_file():
                return (self.work / name).read_text(encoding="utf-8")
            time.sleep(0.02)
        return None

    def _play(self):
        queue = secop1.load_queue(self.work.parent)
        self._trace(stage="awaiting_manual_login")
        if self._wait("operator-ready.flag") in {None, "stop"}:
            self._trace(stage="manual_login_stopped")
            self.code = 0
            return
        self._trace(stage="awaiting_batch_confirmation")
        confirmed = self._wait("confirmed-batch.flag")
        if confirmed != queue["batch_sha256"]:
            self._trace(stage="preflight_done", reason="batch_confirmation_missing_or_mismatch")
            self.code = 0
            return
        items = [
            {
                "document_id": i["document_id"],
                "outcome": "stored" if self.store else "rejected",
                "posts_forwarded": 1,
            }
            for i in queue["items"]
        ]
        self._trace(stage="batch_done", batch={"items": items}, posts_forwarded=len(items))
        self.code = 0

    def wait(self):
        self.thread.join(10)
        return self.code


def make(tmp_path, constancias=("26-13-14853913",), *, store=True, records=None):
    root = tmp_path / "runs"
    queue = queue_run(root, list(constancias))
    write_panel(root, records or [record(c) for c in constancias])
    workers, analyses, refreshes = [], [], []

    def spawn(argv, **_):
        assert Path(argv[1]).name == "eureka_nacional_secop1_acquire.py"
        worker = FakeWorker(root / argv[2], store=store)
        workers.append(worker)
        return worker

    def execute(argv, timeout):
        analyses.append(argv)
        return 0

    controller = assist.Secop1Assist(
        root, spawn=spawn, execute=execute, refresh=lambda: refreshes.append(1)
    )
    return controller, queue, workers, analyses, refreshes, root


def wait_for(predicate, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    raise AssertionError("tiempo agotado")


def test_queue_preview_shows_documents_and_digest_without_profile_references(tmp_path):
    controller, queue, *_ = make(tmp_path, ["26-13-14853913", "26-13-14854120"])
    preview = controller.readiness(RUN)

    assert preview["ready"] is True
    assert preview["queue"]["batch_sha256"] == queue["batch_sha256"]
    assert [d["constancia"] for d in preview["queue"]["documents"]] == [
        "26-13-14853913",
        "26-13-14854120",
    ]
    assert preview["queue"]["limits"]["posts_per_document"] == 1
    assert preview["queue"]["limits"]["stop_after_consecutive_failures"] == 2
    assert "ref:" not in json.dumps(preview)  # internal references never reach the browser


def test_full_assisted_flow_with_operator_buttons_then_local_analysis(tmp_path):
    controller, queue, _workers, analyses, refreshes, root = make(tmp_path)
    token = controller.readiness(RUN)["confirmation_id"]
    assert controller.start(token)["started"] is True
    wait_for(
        lambda: (
            controller.status()["session"]
            and controller.status()["session"].get("stage") == "awaiting_manual_login"
        )
    )

    assert controller.confirm(queue["batch_sha256"])["accepted"] is False  # not yet
    assert controller.operator_ready()["accepted"] is True
    wait_for(lambda: controller.status()["session"].get("stage") == "awaiting_batch_confirmation")
    assert controller.confirm("f" * 64)["reason"] == "hash_distinto_al_mostrado"
    assert controller.confirm(queue["batch_sha256"])["accepted"] is True
    wait_for(lambda: not controller.status()["active"])

    session = controller.status()["session"]
    assert session["status"] == "finalizada"
    assert session["outcomes"][0] == {
        "constancia": "26-13-14853913",
        "outcome": "stored",
        "reason": None,
    }
    assert session["analysis"] == "terminado"
    assert Path(analyses[0][1]).name == "eureka_nacional_secop1_flow.py"
    assert analyses[0][analyses[0].index("--only-constancia") + 1] == "26-13-14853913"
    assert refreshes
    assert not (root / panel.PANEL_DIR / ui_run.LOCK_FILE).exists()


def test_stop_before_login_sends_nothing_and_releases_the_lock(tmp_path):
    controller, _, workers, analyses, _, root = make(tmp_path)
    controller.start(controller.readiness(RUN)["confirmation_id"])
    wait_for(lambda: controller.status()["session"].get("stage") == "awaiting_manual_login")
    assert controller.stop()["accepted"] is True
    wait_for(lambda: not controller.status()["active"])

    assert "batch_done" not in workers[0].stages
    assert analyses == []
    assert not (root / panel.PANEL_DIR / ui_run.LOCK_FILE).exists()


def test_attempted_documents_are_never_offered_again(tmp_path):
    controller, queue, *_ = make(tmp_path, ["26-13-14853913", "26-13-14854120"])
    path = acquire.attempt_path(tmp_path / "runs" / RUN, queue["items"][0]["document_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    preview = controller.readiness(RUN)

    assert [d["constancia"] for d in preview["queue"]["documents"]] == ["26-13-14854120"]
    assert preview["queue"]["already_attempted"] == 1


def test_single_use_confirmation_and_shared_lock(tmp_path):
    controller, *_, root = make(tmp_path)
    token = controller.readiness(RUN)["confirmation_id"]
    lock = root / panel.PANEL_DIR / ui_run.LOCK_FILE
    lock.write_text("búsqueda en curso")

    assert controller.start(token)["reason"] == "corrida_activa"
    assert controller.start(token)["reason"] == "confirmacion_invalida_o_vencida"


def test_queues_are_ordered_by_open_deadline_and_priority(tmp_path):
    root = tmp_path / "runs"
    queue_run(root, ["26-13-1"], run="en01-secop1inv_a_q1")
    queue_run(root, ["26-13-2"], run="en01-secop1inv_b_q1")
    write_panel(
        root,
        [
            record("26-13-1", deadline="2026-12-05T10:00:00-05:00"),
            record("26-13-2", deadline="2026-12-02T10:00:00-05:00"),
        ],
    )
    controller = assist.Secop1Assist(root, spawn=None, execute=None, refresh=lambda: None)

    assert [q["run"] for q in controller.queues()] == ["en01-secop1inv_b_q1", "en01-secop1inv_a_q1"]
