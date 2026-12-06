"""A requirement read from its context and its non-compliance consequence, together.

Reproduces the documentary context of the Puerto Gaitán invitation MC-SADR-120-2026
(page 12, «13.2 EXPERIENCIA MÍNIMA»; page 13, «EL NO CUMPLIMIENTO DEL REQUISITO DE
EXPERIENCIA … NO CUMPLE»). Neither half alone is a requirement; Cocorná and Sabanalarga stay
explicit waivers; RUT, economic activity, optional forms and informative references never
read as experience requirements. Offline, synthetic fragments.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from eureka_nacional_experience import classify_experience, experience_consequence
from eureka_nacional_findings import assess_finding
from test_eureka_nacional_waiver_controls import COCORNA, SABANALARGA

REQ, NEG = "EXIGENCIA", "NEG_CONCLUSIVA"
BASIS = "experience_requirement_with_consequence"

HEADER = (
    "FORMATO INVITACIÓN PÚBLICA SELECCIÓN DE MÍNIMA CUANTÍA\n"
    "Código: SCO-FR-120 Versión: 01 Vigencia: 01/08/2025\n"
)
MANDATE = (
    "Deberá anexar mínimo una (1) certificación de experiencia o actas de liquidación de "
    "contratos celebrados, ejecutados,\nrecibidos a satisfacción, en la modalidad del presente "
    "proceso, y cuyo objeto y/o actividades estén relacionado igual o\nsimilar con el objeto, "
    "con entidades públicas y/o empresas privadas, cuyo valor sumado sea igual o superior al "
    "100% del presupuesto oficial, expresado en\nSMLMV (8,29 SMLMV) a la fecha de su ejecución."
)
MIPYME = (
    "Si el proponente está clasificado como MIPYME, la experiencia que se debe acreditar para "
    "participar en el presente\nproceso de selección será: deberá anexar mínimo una (1) y máximo "
    "dos (2) certificaciones de experiencia."
)
CONSEQUENCE = (
    "Si el contrato que se pretende hacer valer contiene varios proyectos, se tendrá en cuenta "
    "el valor pagado por la ejecución de las actividades, teniendo en cuenta el porcentaje de "
    "participación que hubiese tenido en el mismo EL NO CUMPLIMIENTO DEL REQUISITO DE "
    "EXPERIENCIA O SU INDEBIDA ACREDITACIÓN DARÁ LUGAR A EVALUAR LA OFERTA COMO NO CUMPLE "
    "TÉCNICAMENTE."
)


def gaitan(page12_body=MANDATE, page13=CONSEQUENCE, *, extra=None):
    pages = {
        9: HEADER + "13. REQUISITOS MÍNIMOS HABILITANTES\n13.1 CAPACIDAD JURÍDICA\n"
        "Los proponentes deben cumplir con los siguientes requisitos de orden jurídico.",
        12: HEADER + "Página 12 de 37\n13.2 EXPERIENCIA MÍNIMA\n\n" + page12_body + "\n\n" + MIPYME,
        13: HEADER + "Página 13 de 37\n" + page13,
    }
    pages.update(extra or {})
    return pages


def document(pages, name="MC-SADR-120-2026 INVITACION PUBLICA"):
    return {
        "document_id": name,
        "name": name,
        "extension": "pdf",
        "role": "primary",
        "role_hint": None,
        "role_source": "filename",
        "complete": True,
        "fragments": [
            SimpleNamespace(
                text=text,
                source_locator={"page_number": page, "extraction_method": "native_pdf_text"},
            )
            for page, text in sorted(pages.items())
        ],
    }


def outcome(pages):
    doc = document(pages)
    classification = classify_experience([doc], inventory_complete=True)
    return classification, assess_finding(classification, [doc], identifiers=[], human_reviews=[])


def requirements(classification):
    return [e for e in classification["evidence"] if e["assertion_type"] == REQ]


# ---------------------------------------------------------------- Puerto Gaitán


def test_puerto_gaitan_requirement_with_its_consequence_is_experience_required():
    classification, finding = outcome(gaitan())

    assert classification["status"] == "experience_required"
    assert finding["category"] == "experience_required"
    [evidence] = requirements(classification)
    assert (evidence["page"], evidence["basis"], evidence["scope"]) == (12, BASIS, "general_bidder")
    assert evidence["excerpt"].startswith("Deberá anexar mínimo una (1) certificación")
    assert evidence["corroboration"]["page"] == 13
    assert "no cumplimiento del requisito de experiencia" in evidence["corroboration"]["excerpt"]
    assert "no cumple" in evidence["corroboration"]["excerpt"]
    [indication] = [i for i in finding["requirement_indications"] if i["basis"] == BASIS]
    assert indication["page"] == 12
    assert indication["corroboration"]["page"] == 13


def test_the_consequence_on_the_same_page_also_corroborates():
    classification, _ = outcome(gaitan(MANDATE + "\n" + CONSEQUENCE, "Página 13 de 37"))
    [evidence] = requirements(classification)
    assert evidence["corroboration"]["page"] == 12


# ---------------------------------------------------------------- neither half alone


def test_the_requirement_context_without_a_consequence_stays_as_before():
    classification, _ = outcome(gaitan(page13="Página 13 de 37\nCRITERIOS DE DESEMPATE"))
    assert not requirements(classification)
    assert classification["status"] != "experience_required"


def test_a_consequence_without_a_requirement_clause_creates_nothing():
    classification, _ = outcome(gaitan(page12_body="Ver numeral siguiente."))
    assert not requirements(classification)


def test_a_consequence_far_from_the_requirement_does_not_corroborate_it():
    far = gaitan(page13="Página 13 de 37\nCRONOGRAMA", extra={15: HEADER + CONSEQUENCE})
    assert not requirements(outcome(far)[0])


@pytest.mark.parametrize(
    "consequence",
    [
        "El no cumplimiento del requisito de experiencia no dará lugar al rechazo de la oferta.",
        "El incumplimiento del requisito de experiencia, cuando se exija, dará lugar al rechazo.",
        "El no cumplimiento de los requisitos habilitantes dará lugar al rechazo.",  # generic
    ],
)
def test_negated_hypothetical_or_generic_consequences_do_not_count(consequence):
    assert experience_consequence(consequence) is None
    assert not requirements(outcome(gaitan(page13=consequence))[0])


@pytest.mark.parametrize(
    "consequence",
    [
        "EL NO CUMPLIMIENTO DEL REQUISITO DE EXPERIENCIA DARÁ LUGAR A EVALUAR LA OFERTA COMO "
        "NO CUMPLE.",
        "El incumplimiento de los requisitos habilitantes de experiencia será causal de rechazo.",
        "Si el proponente no acredita la experiencia mínima, la oferta será rechazada.",
        "Si el oferente no acredita experiencia la propuesta será declarada no habilitada.",
    ],
)
def test_explicit_consequences_are_recognized(consequence):
    assert experience_consequence(consequence)


def test_the_mipyme_alternative_keeps_its_limited_scope():
    classification, _ = outcome(gaitan())
    mipyme = [e for e in classification["evidence"] if "MIPYME" in e["excerpt"]]
    assert mipyme
    assert all(e["assertion_type"] != REQ for e in mipyme)


# ---------------------------------------------------------------- negative controls


@pytest.mark.parametrize(
    "body",
    [
        # RUT and economic activity: another subject, not experience.
        "Deberá anexar el RUT actualizado en el que conste como actividad económica el código "
        "4690 comercio al por mayor no especializado.",
        "Deberá acreditar una (1) actividad económica inscrita en el RUT relacionada con el "
        "objeto.",
        # Optional forms.
        "Podrá anexar el Anexo No 2 Formato de Experiencia Relacionada, de manera opcional.",
        "El formato de experiencia es opcional y solo informativo.",
        # Informative references.
        "La experiencia se verificará conforme a lo indicado en el numeral 13.2.",
        "Ver Anexo No 2 Formato de Experiencia Relacionada.",
        # Other documents of the offer.
        "Deberá anexar dos (2) copias de la oferta económica debidamente firmadas.",
        # The personnel, not the bidder.
        "El contratista deberá contratar personal con experiencia específica para su ejecución.",
    ],
)
def test_other_demands_under_the_heading_are_never_experience_requirements(body):
    classification, finding = outcome(gaitan(page12_body=body))
    assert not [e for e in requirements(classification) if e["basis"] == BASIS]
    assert classification["status"] != "experience_required"
    assert finding["category"] != "experience_required"


# ---------------------------------------------------------------- positive controls


def test_cocorna_stays_an_explicit_waiver():
    classification, finding = outcome(COCORNA)
    assert classification["status"] == "no_experience_required"
    assert finding["category"] == "confirmed"


def test_sabanalarga_stays_an_explicit_waiver():
    classification, finding = outcome(SABANALARGA)
    assert classification["status"] == "no_experience_required"
    assert finding["category"] == "confirmed"


def test_consequence_boilerplate_never_overturns_a_waiver():
    # Template text on consequences, in a document that waives experience.
    pages = {
        **COCORNA,
        11: "El no cumplimiento del requisito de experiencia dará lugar al rechazo.",
    }
    classification, finding = outcome(pages)
    assert classification["status"] == "no_experience_required"
    assert finding["category"] == "confirmed"
