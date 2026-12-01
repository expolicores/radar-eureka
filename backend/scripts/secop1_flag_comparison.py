"""Comparación reproducible OFF/ON de EUREKA_SECOP1_DOCUMENTS_ENABLED; sin red.

Ejecuta la corrida CDP real de Regional (``build_run_service``: mismo repositorio, mismo
pipeline documental, extracción, OCR, scoring, alertas, admission y review policy) sobre una
base PostgreSQL de pruebas recién migrada para cada modo. Solo se sustituyen:
- la fuente: reproduce filas e inventario capturados (``replay.json``), sin Edge/CDP ni red;
- el reloj: congelado en el corte de la captura para frescura/vigencia.

Requiere TEST_DATABASE_URL (base ``*_test``); nunca usa DATABASE_URL. Herramienta de
validación, no dependencia runtime.

Uso:
    python scripts/secop1_flag_comparison.py --fixture tests/fixtures/secop1/beteitiva \
        --output .local/secop1-comparison/beteitiva
"""

import argparse
import functools
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
for entry in (BACKEND / "src", BACKEND / "scripts"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from public_procurement.documents.services import build_document_service  # noqa: E402
from public_procurement.eureka.services import build_eureka_details_service  # noqa: E402
from public_procurement.licitaciones_cdp import secop1_inventory  # noqa: E402
from public_procurement.licitaciones_cdp.adapters import LicitacionesInfoSource  # noqa: E402
from public_procurement.licitaciones_cdp.services import (  # noqa: E402
    build_run_service,
    secop1_source_options,
)
from public_procurement.shared.config import load_settings  # noqa: E402
from public_procurement.shared.database import create_db_engine  # noqa: E402
from public_procurement.shared.persistence import create_session_factory  # noqa: E402
from public_procurement.shared.testing import settings_for_test_database  # noqa: E402

HEADERS = ["Nombre", "Tipo", "Tamaño", "Fecha publicación del documento", "Documento"]
SUMMARY_KEYS = (
    "unique_processes_total",
    "unique_processes_recent",
    "secop_ii_total",
    "secop_ii_recent",
    "secop_ii_open",
    "secop_ii_closed",
    "secop_ii_unknown",
    "provider_status_deadline_conflicts",
)


class ReplayClient:
    """Solo el endpoint de inventario, con la tabla SECOP I reconstruida; cuenta solicitudes."""

    def __init__(self, inventories: dict[str, list[dict[str, Any]]], contracts: dict[int, str]):
        self.inventories, self.contracts = inventories, contracts
        self.requests: list[dict[str, Any]] = []

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        if path != secop1_inventory.DOCUMENT_ENDPOINT:
            raise RuntimeError("Replay: endpoint fuera de alcance.")
        self.requests.append({"path": path, **payload})
        documents = self.inventories[self.contracts[payload["idContrato"]]]
        if payload["page"] != 1:
            return {"status": 1, "cantidad": len(documents), "documentos": []}
        rows = [
            [
                d["name"],
                # Markup real observado en Licitaciones.info (2026-12-01). El replay no
                # conserva la fecha publicada: la celda queda vacía, nunca inventada.
                f"<img src='/img/extensiones/{d['extension']}.svg' class='table_icono_tipo' />",
                f"<span class='text-nowrap'>{d['displayed_size']}</span>",
                "",
                f"<a onclick='window.openDocumentoSecop1(\"{d['relative_path']}\")'>"
                "<i class='icon-Descargas-click'></i> Descargar</a>",
            ]
            for d in documents
        ]
        return {
            "status": 1,
            "cantidad": len(rows),
            "documentos": {"encabezados": HEADERS, "campos": rows},
        }


class ReplaySource(LicitacionesInfoSource):
    """La fuente real con discovery y transporte reproducidos; fetch/inventario sin cambios."""

    def __init__(self, observer: Any, replay: dict[str, Any], now: datetime, **options: Any):
        super().__init__(observer, **options)
        self.replay, self.now = replay, now
        modules = dict(self.modules)
        for name, function in (("freshness", "apply_freshness"), ("validity", "apply_validity")):
            original = modules[name]
            proxy = SimpleNamespace(**vars(original))
            setattr(proxy, function, functools.partial(getattr(original, function), now=now))
            modules[name] = proxy
        self.modules = modules
        contracts = {
            int(p["id_contrato"]): p["raw_source_reference"]["Link"].rsplit("=", 1)[1]
            for p in replay["processes"]
        }
        self.client = ReplayClient(replay["inventories"], contracts)

    def __enter__(self) -> "ReplaySource":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def discover(self) -> tuple[dict[str, Any], dict[str, Any]]:
        rows = [
            {k: v for k, v in p.items() if k != "reconstructed_fields"}
            for p in self.replay["processes"]
        ]
        rows, _, _ = self.modules["freshness"].apply_freshness(rows, 7)
        rows, _, _ = self.modules["validity"].apply_validity(rows)
        # Mismo anotado que LicitacionesInfoSource.discover.
        processes = [
            self.modules["sources"].annotate_source(self._with_secop1_capability(p)) for p in rows
        ]
        self.processes = {p["source_identity"]: p for p in processes if p.get("source_identity")}
        summary = dict.fromkeys(SUMMARY_KEYS, 0)
        summary.update(
            total_rows_received=len(rows),
            unique_processes_total=len(rows),
            unique_processes_recent=sum(bool(p.get("recent")) for p in rows),
            queries=[],
            warnings=[],
        )
        return {"processes": processes}, summary


def migrate(database_url: str) -> None:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["database_url"] = database_url
    command.downgrade(config, "base")
    command.upgrade(config, "head")


def describe(item: dict[str, Any], sessions: Any, settings: Any) -> dict[str, Any]:
    metadata = item["metadata"]
    reference = metadata.get("source_identity")
    documents = build_document_service(sessions, settings)
    details = build_eureka_details_service(sessions, settings).get(reference)
    stored = []
    for document in documents.list_documents(reference):
        version = documents.latest_version(document.id)
        stored.append(
            {
                "id_documento": document.source.id_documento,
                "dataset_id": document.source.dataset_id,
                "original_name": document.source.original_name,
                "acquisition_reference": document.source.acquisition_reference,
                "status": str(document.status),
                "sha256": version.sha256 if version else None,
                "observed_size": version.observed_size if version else None,
            }
        )
    decision = item.get("decision") or {}
    snapshot = decision.get("snapshot") or {}
    quality = details.quality if details else {}
    coverage = quality.get("extraction_coverage") or {}
    review = item.get("document_review") or {}
    facts = []
    for fact in review.get("facts") or []:
        sources = (fact.get("source_locator") or {}).get("sources") or []
        locators = [s.get("locator") or {} for s in sources]
        facts.append(
            {
                "fact_type": fact.get("fact_type"),
                "value": fact.get("string_value") or fact.get("numeric_value"),
                "unit": fact.get("unit"),
                "suspicious": fact.get("suspicious"),
                "usable_as_complete_evidence": fact.get("usable_as_complete_evidence"),
                "provenance": sorted(
                    {
                        f"{s.get('original_name')}#p{loc.get('page_number')}"
                        f":{loc.get('extraction_method')}"
                        for s, loc in zip(sources, locators, strict=True)
                    }
                ),
            }
        )
    return {
        "identity": reference,
        "provider_source": metadata.get("provider_source"),
        "document_capable": metadata.get("document_capable"),
        "documents": sorted(stored, key=lambda d: d["id_documento"]),
        "enrichment_status": details.enrichment_status if details else None,
        "document_status": snapshot.get("document_status") or quality.get("document_status"),
        "evidence_level": snapshot.get("evidence_level") or quality.get("evidence_level"),
        "document_sufficiency": snapshot.get("document_sufficiency"),
        "coverage": {
            "coverage_complete": coverage.get("coverage_complete"),
            "documents": [
                {
                    "original_name": d.get("original_name"),
                    "coverage_complete": d.get("coverage_complete"),
                    "status": (d.get("diagnostics") or {}).get("status"),
                    "pages": len((d.get("diagnostics") or {}).get("native_quality") or []),
                    "ocr_required_pages": len(
                        (d.get("diagnostics") or {}).get("required_pages") or []
                    ),
                }
                for d in coverage.get("documents") or []
            ],
        },
        "facts": sorted(facts, key=lambda f: (str(f["fact_type"]), str(f["value"]))),
        "candidate_categories": snapshot.get("category"),
        "warnings": sorted({w["code"] for w in item.get("warnings", [])}),
        "errors": sorted({e["code"] for e in item.get("errors", [])}),
        "requires_manual_document_review": item.get("requires_manual_document_review"),
        "manual_review_reasons": item.get("manual_review_reasons"),
        "decision": {
            "create": decision.get("create"),
            "confirmed": decision.get("confirmed"),
            "priority": decision.get("priority"),
            "review_required": decision.get("review_required"),
            "reasons": sorted(r.get("code", str(r)) for r in decision.get("reasons", [])),
            "score": snapshot.get("score"),
            "confirmed_matches": snapshot.get("confirmed_matches"),
        },
        "alert_created": item.get("alert_created"),
        "outcome": item.get("outcome"),
        "reason": item.get("reason"),
        "stage": item.get("stage"),
        "review_candidate": item.get("review_candidate"),
        "review_admission_reasons": item.get("review_admission_reasons"),
        "review_rejection_reason": item.get("review_rejection_reason"),
    }


def run_mode(enabled: bool, replay: dict[str, Any], catalog: Path, work: Path) -> dict[str, Any]:
    base = settings_for_test_database(load_settings())
    profile = replay["processes"][0]["profile_id"]
    settings = base.model_copy(
        update={
            "local_storage_path": work / ("on" if enabled else "off") / "documents",
            "eureka_secop1_documents_enabled": enabled,
            "secop1_verified_binaries_path": catalog.resolve(),
            "licitaciones_profile_id": profile,
        }
    )
    migrate(settings.database_url)
    engine = create_db_engine(settings)
    try:
        sessions = create_session_factory(engine)
        service = build_run_service(sessions, settings)
        now = datetime.fromisoformat(replay["cutoff"])
        sources: list[ReplaySource] = []

        def factory(event: Any) -> ReplaySource:
            source = ReplaySource(
                event,
                replay,
                now,
                profile_id=profile,
                **secop1_source_options(service.settings),
            )
            sources.append(source)
            return source

        service.source_factory = factory
        service.clock = lambda: now
        run = service.run()
        return {
            "flag": enabled,
            "run_status": run["status"],
            "rule_version": run["rule_version"],
            "provider_requests": len(sources[0].client.requests) if sources else 0,
            "metrics": {
                k: run["metrics"].get(k)
                for k in (
                    "documents",
                    "documents_selected",
                    "extraction_attempted",
                    "extraction_succeeded",
                    "manual_review",
                    "metadata_only",
                    "alerts_created",
                    "commercially_eligible",
                )
            },
            "processes": [describe(i, sessions, service.settings) for i in run["items"]],
        }
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixture", type=Path, required=True, help="Contiene replay.json")
    parser.add_argument("--catalog", type=Path, help="Catálogo verificado (por defecto, fixture)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    replay = json.loads((args.fixture / "replay.json").read_text(encoding="utf-8"))
    catalog = args.catalog or args.fixture
    with tempfile.TemporaryDirectory(prefix="secop1-compare-") as temporary:
        work = Path(temporary)
        report = {
            "fixture": str(args.fixture),
            "catalog": str(catalog),
            "cutoff": replay["cutoff"],
            "replay_notes": replay.get("notes", []),
            "off": run_mode(False, replay, catalog, work),
            "on": run_mode(True, replay, catalog, work),
        }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "comparison.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    print(f"Comparación OFF/ON -> {args.output / 'comparison.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
