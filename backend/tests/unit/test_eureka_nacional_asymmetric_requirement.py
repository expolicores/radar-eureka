"""Asymmetric rule: an explicit, general, contractual requirement in a complete governing
document concludes «experiencia exigida» while only administrative or support documents
remain unverified. Amendments, notices, limitations, unknown documents, drafts, seniority,
limited scope and contradictions still block; waivers keep needing every document.
Offline, synthetic fragments."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from eureka_nacional_experience import classify_experience, pending_category
from eureka_nacional_findings import assess_finding
from test_eureka_nacional_waiver_controls import COCORNA, SABANALARGA

REQUIREMENT = {
    9: "13. REQUISITOS HABILITANTES\n13.1 CAPACIDAD JURÍDICA\nCarta de presentación.",
    12: "13.2 EXPERIENCIA DEL PROPONENTE\n"
    "El proponente deberá acreditar experiencia mediante la presentación de dos (2) contratos "
    "ejecutados cuyo objeto sea el suministro de papelería y cuya sumatoria sea igual o "
    "superior al 100 % del presupuesto oficial.",
}


def governing(pages, name="INVITACIÓN PÚBLICA MC-050-2026", complete=True):
    return {
        "document_id": name,
        "name": name,
        "extension": "pdf",
        "role": "primary",
        "role_hint": None,
        "complete": complete,
        "fragments": [
            SimpleNamespace(
                text=text,
                source_locator={"page_number": page, "extraction_method": "native_pdf_text"},
            )
            for page, text in sorted(pages.items())
        ],
    }


def pending(name, role="unknown", **extra):
    return {
        "document_id": name,
        "name": name,
        "extension": "pdf",
        "role": role,
        "role_hint": None,
        "complete": False,
        "validation_gap": "no_descargado",
        **extra,
    }


def classify(*documents, inventory_complete=True):
    return classify_experience(list(documents), inventory_complete=inventory_complete)


# Administrative, and blocking under the previous formal rule (unlike a CDP, which that rule
# already treated as non-governing): exercises the asymmetric branch itself.
RISK_MATRIX = "MATRIZ DE RIESGO SUMINISTRO"

ADMINISTRATIVE = [
    "CDP 758",
    "Solicitud CDP",
    "3. CDP2026539-tinta toner (1)",
    "dispinibulidad presupuestal",
    "SOLICITUD PLAN ANUAL DE ADQUISICIONES",
    "BIPIN20261007_11290184",
    "MC-SADR-120-2026 ESTUDIO DE MERCADO",
    "ESTUDIO DEL SECTOR MSS-MC-034-2026",
    "ANALISIS DE SECTOR - COMPRA DE TONERS",
    "MATRIZ DE RIESGO SUMINISTRO",
    "Memorando Comite Evaluador. SECOP",
    "ACTA N 007 COMITE DE ORDEN PUBLICO",
    "SOLICITUD DE LA NECESIDAD DOTACION 2026",
]


# ---------------------------------------------------------------- the rule applies


def test_administrative_and_support_pending_documents_do_not_block_a_requirement():
    classification = classify(
        governing(REQUIREMENT),
        *(pending(name) for name in ADMINISTRATIVE),
        pending("ESTUDIOS PREVIOS", role="support"),
        pending("ESPECIFICACIONES TECNICAS FONSET", role="support"),
        pending("ESTUDIOS Y DOCUMENTOS PREVIOS MANTENIMIENTO"),
    )

    assert classification["status"] == "experience_required"
    assert classification["reason"] == "explicit_requirement_administrative_pending"
    rule = classification["asymmetric_requirement"]
    assert rule["applies"] is True
    assert rule["unmet"] == []
    assert rule["clauses"][0]["page"] == 12
    assert [r["document"] for r in rule["residual_risks"]] == [
        "ESTUDIOS PREVIOS",
        "ESTUDIOS Y DOCUMENTOS PREVIOS MANTENIMIENTO",
    ]
    assert classification["classification_method"] == "en01-contextual-v6"


def test_the_finding_becomes_experience_required():
    doc, cdp = governing(REQUIREMENT), pending(RISK_MATRIX)
    classification = classify(doc, cdp)
    finding = assess_finding(classification, [doc, cdp], identifiers=[], human_reviews=[])
    assert finding["category"] == "experience_required"


def test_with_nothing_pending_the_previous_formal_rule_still_decides():
    classification = classify(governing(REQUIREMENT))
    assert (classification["status"], classification["reason"]) == (
        "experience_required",
        "explicit_bidder_requirement",
    )


@pytest.mark.parametrize("name", ADMINISTRATIVE)
def test_administrative_titles(name):
    assert pending_category(pending(name)) == "administrativo"


# ---------------------------------------------------------------- what still blocks


@pytest.mark.parametrize(
    ("document", "category"),
    [
        (pending("MC-SADR-120-2026 INICIO DE PROCESO"), "funcion_desconocida"),
        (pending("698 SUMINISTRO DRONE (1)"), "funcion_desconocida"),
        (pending("2. ACUERDO 007 DE 2026_ESCANEADO-Traslado"), "funcion_desconocida"),
        (pending("AVISO- LIMITACIÓN DE CONVOCATORIA"), "posible_adenda_o_aviso"),
        (pending("7. Respuesta LIMITACIÓN IPMC 051-2026"), "posible_adenda_o_aviso"),
        (pending("Aclaración No. 1"), "posible_adenda_o_aviso"),
        (pending("Adenda 1", role="amendment"), "rector_o_adenda"),
        (pending("INVITACION", role="primary"), "rector_o_adenda"),
        (pending("InvitacionPublica_", role_hint="primary"), "rector_o_adenda"),
        (pending("3-ANEXO 01 REQUISITOS HABILITANTES", role="support"), "soporte_con_requisitos"),
    ],
)
def test_possibly_governing_or_unknown_pending_documents_still_block(document, category):
    assert pending_category(document) == category
    classification = classify(governing(REQUIREMENT), pending(RISK_MATRIX), document)
    assert classification["status"] == "not_resolved"
    assert classification["asymmetric_requirement"]["applies"] is False
    assert [b["document"] for b in classification["asymmetric_requirement"]["blocking"]] == [
        document["name"]
    ]


def test_a_draft_of_the_call_never_concludes():
    doc = governing(REQUIREMENT, name="2 Proyecto Invitacion Pùblica 11 Papelería")
    classification = classify(doc, pending(RISK_MATRIX))
    assert classification["status"] == "not_resolved"
    assert "rector_definitivo" in classification["asymmetric_requirement"]["unmet"]


@pytest.mark.parametrize(
    "clause",
    [
        "Para el proponente persona jurídica, se deberá certificar una experiencia mínima de "
        "siete (7) años, contada a partir de la fecha de matrícula registrada en el certificado "
        "de existencia y representación legal.",
        "Los proponentes deberán acreditar su experiencia general mediante el Certificado de "
        "Existencia y Representación Legal, con existencia igual o mayor a un (01) año.",
    ],
)
def test_seniority_is_not_contractual_experience(clause):
    pages = {**REQUIREMENT, 12: "13.2 EXPERIENCIA DEL PROPONENTE\n" + clause}
    classification = classify(governing(pages), pending(RISK_MATRIX))
    assert classification["status"] != "experience_required"


def test_an_incomplete_governing_document_or_inventory_never_concludes():
    assert classify(governing(REQUIREMENT, complete=False), pending(RISK_MATRIX))["status"] != (
        "experience_required"
    )
    classification = classify(
        governing(REQUIREMENT), pending(RISK_MATRIX), inventory_complete=False
    )
    assert classification["status"] != "experience_required"
    assert "inventario_completo" in classification["asymmetric_requirement"]["unmet"]


def test_a_limited_scope_clause_still_blocks():
    pages = {
        **REQUIREMENT,
        13: "CRITERIO DIFERENCIAL MIPYME\nSolo para mipymes, la experiencia se acreditará con "
        "un (1) contrato ejecutado.",
    }
    classification = classify(governing(pages), pending(RISK_MATRIX))
    assert classification["status"] != "experience_required"


def test_a_contradiction_still_makes_the_case_ambiguous():
    pages = {**REQUIREMENT, 14: "3.1 EXPERIENCIA\nPara este proceso no se exigirá experiencia."}
    classification = classify(governing(pages), pending(RISK_MATRIX))
    assert classification["status"] == "experience_ambiguous"
    assert classification["reason"] == "conflicting_clauses"


# ---------------------------------------------------------------- waivers stay strict


def waiver(pages, name):
    return {**governing(pages, name=name)}


@pytest.mark.parametrize(("pages", "name"), [(COCORNA, "Cocorná"), (SABANALARGA, "Sabanalarga")])
def test_explicit_waivers_keep_their_result(pages, name):
    classification = classify(waiver(pages, name))
    assert classification["status"] == "no_experience_required"


@pytest.mark.parametrize(("pages", "name"), [(COCORNA, "Cocorná"), (SABANALARGA, "Sabanalarga")])
def test_a_waiver_still_needs_every_document_even_administrative_ones(pages, name):
    classification = classify(waiver(pages, name), pending("CDP 22"))
    assert classification["status"] == "not_resolved"
    assert classification["reason"] == "favorable_requires_corroboration"
    assert classification["asymmetric_requirement"]["applies"] is False
