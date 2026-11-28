"""Offline regression tests: only real contracting procedures that accept offers enter the
opportunity flow. The nature comes from the procedure (modality, object opening, provider
status), never from the names of its documents."""

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_commercial as commercial
import eureka_nacional_en01 as en01
import eureka_nacional_next_lot as next_lot
import eureka_nacional_panel as panel
from eureka_nacional_procedure import offers_closed_by_status, procedure_nature
from licitaciones_freshness import BOGOTA

CONFIG = Path(__file__).resolve().parents[2] / "config"
CUTOFF = datetime(2026, 11, 19, 12, tzinfo=BOGOTA)
MINIMA = "Contratación mínima cuantía"
RFI = "Solicitud de información a los Proveedores (SECOPII)"


def nature(obj, modality=MINIMA, status="Published"):
    return procedure_nature({"object": obj, "modality": modality, "provider_status": status})


# ---------------------------------------------------------------- nature of the procedure


@pytest.mark.parametrize(
    "obj",
    [
        "Adquisición de elementos de protección personal para los funcionarios",
        "Cotización adquisición de papelería y útiles de oficina",
        "Estudio de mercado para la adquisición de equipos de cómputo",
    ],
)
def test_requests_for_information_are_preparatory_whatever_the_object(obj):
    result = nature(obj, modality=RFI)

    assert result["nature"] == "preparatory"
    assert result["reason"] == "solicitud_de_informacion_o_estudio_de_mercado"


def test_drafts_that_do_not_accept_offers_yet_are_preparatory():
    result = nature("Adquisición de elementos tecnológicos", status="Borrador")

    assert result == {
        "nature": "preparatory",
        "reason": "borrador_sin_recepcion_de_ofertas",
        "evidence": "estado del proveedor: Borrador",
    }


@pytest.mark.parametrize(
    "obj",
    [
        # A real call mentioning its supporting market study, sector analysis or quotations.
        "Adquisición de papelería conforme al estudio de mercado y las cotizaciones recibidas",
        "Suministro de dotación de acuerdo con el análisis del sector y el estudio previo",
        "Compraventa de mobiliario; el valor se estableció mediante cotizaciones",
    ],
)
def test_real_calls_are_not_excluded_for_mentioning_market_studies(obj):
    assert nature(obj)["nature"] == "contracting"


@pytest.mark.parametrize(
    ("obj", "modality", "reason"),
    [
        (
            "Cotización adquisición de papelería y útiles de oficina",
            MINIMA,
            "objeto_de_consulta_en_modalidad_contractual",
        ),
        (
            "Solicitud de cotización para la compra de computadores",
            None,
            "objeto_de_consulta_sin_modalidad",
        ),
        (
            "Adquisición de equipos con el fin de realizar el estudio de mercado",
            MINIMA,
            "objeto_de_consulta_en_modalidad_contractual",
        ),
    ],
)
def test_consultation_wording_in_a_contracting_modality_is_undetermined(obj, modality, reason):
    result = nature(obj, modality=modality)

    assert result["nature"] == "undetermined"
    assert result["reason"] == reason


@pytest.mark.parametrize(
    ("status", "closed"),
    [
        ("ClosedForReplies", True),
        ("Awarded", True),
        ("Celebrado", True),
        ("Terminado Anormalmente después de Convocado", True),
        ("Published", False),
        ("Convocado", False),
        (None, False),
    ],
)
def test_provider_statuses_without_offers_close_the_process(status, closed):
    assert offers_closed_by_status({"provider_status": status}) is closed


# ---------------------------------------------------------------- discovery


def notice(identifier, obj, *, modality=MINIMA, status="Published"):
    return {
        "idContrato": identifier,
        "id_fuente_contract": 3,
        "idUltimaFase": f"CO1.NTC.{identifier}",
        "CodigoProceso": f"SIMULADO-{identifier}",
        "TextoDepartamento": "Boyacá",
        "Objeto": obj,
        "FechaPublicacion": "2026-11-18 13:00:00",
        "FechaVencimiento": "2026-11-21 09:00:00",
        "Link": f"https://community.secop.gov.co/Public/?noticeUID=CO1.NTC.{identifier}",
        "modalidad": modality,
        "EstadoProceso": status,
    }


def test_discovery_excludes_preparatory_and_never_selects_undetermined(tmp_path, monkeypatch):
    # Arrange
    rows = [
        notice(1, "Adquisición de papelería y útiles de oficina"),
        notice(2, "Adquisición de elementos de protección personal", modality=RFI),
        notice(3, "Cotización adquisición de papelería y útiles de oficina"),
    ]
    monkeypatch.setattr(en01, "check_session", Mock())
    client = SimpleNamespace(
        post=lambda _path, _payload: {"count": len(rows), "data": rows},
        profile_id="1234567",
        deadline=time.monotonic() + 360,
        requests=1,
    )
    args = SimpleNamespace(
        discovery_pages=1,
        documents=1,
        processes=5,
        recent_days=2,
        discovery_only=True,
        include_secop1=False,
        secop1_processes=0,
    )

    # Act
    assert en01.run(client, args, None, tmp_path, now=CUTOFF) == 0

    # Assert
    stored = json.loads((tmp_path / "processes.json").read_text(encoding="utf-8"))["processes"]
    by_id = {p["source_identity"]: p for p in stored}
    assert by_id["CO1.NTC.1"]["sampled"] is True
    assert by_id["CO1.NTC.2"]["excluded_reason"] == "preparatory_procedure"
    assert by_id["CO1.NTC.2"]["sampled"] is False
    assert by_id["CO1.NTC.3"]["excluded_reason"] is None
    assert by_id["CO1.NTC.3"]["sampled"] is False
    assert by_id["CO1.NTC.3"]["not_selected_reason"] == "procedure_nature_undetermined"


# ---------------------------------------------------------------- panel and next lot


def stored_run(root, processes):
    run = root / "en01-a"
    run.mkdir(parents=True)
    (run / "processes.json").write_text(
        json.dumps({"cutoff": CUTOFF.isoformat(), "processes": processes}), "utf-8"
    )
    rows = [
        {
            "source_identity": p["source_identity"],
            "source": "secop2",
            "excluded_reason": None,
            "commercial_priority": "A",
            "validity_status": "open",
        }
        for p in processes
    ]
    (run / "window_reevaluation_2d.json").write_text(json.dumps({"rows": rows}), "utf-8")


def process(number, obj, *, modality=MINIMA, status="Published"):
    identity = f"CO1.NTC.{number}"
    return {
        "process_reference": f"ref:{number}",
        "source": "secop2",
        "source_identity": identity,
        "object": obj,
        "modality": modality,
        "provider_status": status,
        "deadline_at": (CUTOFF + timedelta(days=2)).isoformat(),
        "department": "Boyacá",
        "inventory_capable": True,
        "excluded_reason": None,
        "inventory_keys": {"idContrato": number, "id_fuente_contract": 3, "idUltimaFase": identity},
    }


def test_panel_keeps_preparatory_records_with_their_cause_and_the_lot_skips_them(tmp_path):
    stored_run(
        tmp_path,
        [
            process(1, "Adquisición de papelería y útiles de oficina"),
            process(2, "Adquisición de elementos de protección personal", modality=RFI),
            process(3, "Cotización adquisición de papelería y útiles de oficina"),
            process(4, "Adquisición de papelería y útiles de oficina", status="ClosedForReplies"),
        ],
    )

    consolidated = panel.consolidate(tmp_path, now=CUTOFF, reviews=[])
    proposal = next_lot.propose(tmp_path, panel=consolidated)

    records = {r["key"]: r for r in consolidated["records"]}
    assert records["CO1.NTC.2"]["view"] == "excluded"
    assert records["CO1.NTC.2"]["procedure"]["reason"] == (
        "solicitud_de_informacion_o_estudio_de_mercado"
    )
    assert records["CO1.NTC.3"]["view"] == "open"
    assert records["CO1.NTC.3"]["procedure"]["nature"] == "undetermined"
    assert records["CO1.NTC.4"]["view"] == "history"
    reasons = {x["identity"]: x["reason"] for x in proposal["not_proposed"]}
    assert reasons["CO1.NTC.3"] == "naturaleza_por_confirmar"
    [lot] = proposal["lots"]
    assert [i["identity"] for i in lot["items"]] == ["CO1.NTC.1"]


# ---------------------------------------------------------------- commercial v4


def test_v4_excludes_laboratory_context_from_food_and_keeps_food_supplies():
    v4 = commercial.load_commercial_profile()
    lab = commercial.assess_commercial(
        v4,
        "Suministro de detectores de crecimiento microbiano en muestras de alimentos y "
        "productos procesados en el laboratorio de salud pública",
        "",
        [],
    )
    food = commercial.assess_commercial(
        v4, "Suministro de refrigerios para las actividades culturales del municipio", "", []
    )

    assert v4.version == "eureka-nacional-commercial-v4"
    assert lab["commercial_exclusion"] == "category_excluded"
    assert {"category": "alimentacion", "phrase": "laboratorio"} in lab["category_exclusions"]
    assert food["primary_category"] == "alimentacion"
    assert (
        commercial.load_commercial_profile(CONFIG / "eureka_nacional_commercial.v3.json").version
        == "eureka-nacional-commercial-v3"
    )
