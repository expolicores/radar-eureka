"""Offline reading of a coverage check run (no request): positive, negative or inconclusive.

Built for the Sabanalarga control case (Personería Municipal de Sabanalarga, Casanare, SECOP I
26-13-14853913, invitation published 28-11-2026). The check run is a discovery-only search
restricted to Casanare: the department filter travels in the request (``ubicacion_filter``),
so its pages are Casanare notices of the configured profile, newest first.

* positivo: the process is in the received rows (it is indexed and the profile delivers it).
* negativo: absent although the run completed with a ready session, its rows are Casanare,
  the feed already shows notices after the weekend, and the pages reach back past the
  publication date. Only then is absence evidence (profile exclusion or not indexed).
* inconcluso: anything else (session or run error, stale feed, pages not reaching the date,
  rows not from Casanare). A negative is never claimed without coverage.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

import eureka_nacional_en01 as runner
from licitaciones_freshness import BOGOTA

TARGET = "secop1:26-13-14853913"
TARGET_CODE = "pmsc-mc-no. 03-2026"
PUBLISHED_ON = "2026-11-28"
STALE_UNTIL = "2026-11-27T18:25"  # newest notice of the three weekend runs
DEPARTMENT = "casanare"


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _moment(value):
    if not value:
        return None
    moment = datetime.fromisoformat(str(value)[:19])
    return moment.replace(tzinfo=BOGOTA)


def evaluate(run):
    data = read_json(run / "processes.json", {}) or {}
    metrics = read_json(run / "metrics.json", {}) or {}
    errors = read_json(run / "errors.json", []) or []
    processes = data.get("processes", []) if isinstance(data, dict) else []
    scope = (data.get("geography") or {}).get("expected_departments") or []
    evidence = {
        "run": run.name,
        "received": len(processes),
        "pages": len(data.get("pages") or []),
        "request_credits_used": metrics.get("request_credits_used"),
        "runner_status": metrics.get("status"),
        "error_codes": sorted({str(e.get("code")) for e in errors if e.get("code")}),
        "geography": scope,
    }
    match = next(
        (
            p
            for p in processes
            if p.get("source_identity") == TARGET
            or (p.get("codigo_proceso") or "").strip().lower() == TARGET_CODE
        ),
        None,
    )
    if match is not None:
        return {
            "result": "positivo",
            "meaning": "Licitaciones.info ya lo entrega en el perfil: estaba pendiente de "
            "indexación cuando se hizo la búsqueda del 29-11.",
            "provider_published_at": match.get("published_at"),
            "deadline_at": match.get("deadline_at"),
            "excluded_reason": match.get("excluded_reason"),
            **evidence,
        }
    dated = [_moment(p.get("published_at")) for p in processes if p.get("published_at")]
    newest, oldest = (max(dated), min(dated)) if dated else (None, None)
    in_department = sum(DEPARTMENT in (p.get("department") or "").lower() for p in processes)
    evidence.update(
        newest_published=newest.isoformat(timespec="minutes") if newest else None,
        oldest_published=oldest.isoformat(timespec="minutes") if oldest else None,
        casanare_rows=in_department,
    )
    reasons = []
    if evidence["runner_status"] != "discovery_completed" or evidence["error_codes"]:
        reasons.append("la corrida no terminó limpia (sesión o error)")
    if [d.lower() for d in scope] != [DEPARTMENT]:
        reasons.append("la corrida no estaba limitada a Casanare")
    if not processes or in_department < len(processes) / 2:
        reasons.append("las filas recibidas no son mayoritariamente de Casanare")
    if newest is None or newest <= _moment(STALE_UNTIL):
        reasons.append("el feed sigue sin avisos posteriores al viernes 27-11 18:25")
    if oldest is None or oldest.date().isoformat() > PUBLISHED_ON:
        reasons.append("las páginas leídas no llegan al 28-11")
    if reasons:
        return {
            "result": "inconcluso",
            "meaning": "Sin evidencia suficiente para afirmar ausencia.",
            "reasons": reasons,
            **evidence,
        }
    return {
        "result": "negativo",
        "meaning": "Con Casanare cubierto hasta antes del 28-11 y el feed actualizado tras el "
        "fin de semana, el proceso no llegó: o el perfil no lo incluye o el proveedor no lo "
        "indexó. Verificar el perfil en Licitaciones.info antes de concluir.",
        **evidence,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", help="Nombre de la corrida en01-… de la comprobación.")
    args = parser.parse_args(argv)
    run = runner.OUTPUT_ROOT / args.run
    if not args.run.startswith("en01-") or run.resolve() != run or not run.is_dir():
        print(json.dumps({"result": "inconcluso", "meaning": "Corrida no encontrada."}))
        return 1
    print(json.dumps(evaluate(run), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
