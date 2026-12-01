"""Explicit waivers of bidder experience: real positive controls and guarding negatives.

Positive controls reproduce the documentary context of two invitations the operator verified
by hand (Concejo Municipal de Cocorná MC-02, page 10; Personería Municipal de Sabanalarga
PMSC-MC-No. 03-2026, page 22). The rules under test are general: «mínima cuantía» is the
procedure, not «experiencia mínima»; a demand on another subject (RUT activity) does not
cancel a waiver; a waiver under the experience heading is not an experience requirement of
the habilitating list; real contradictions stay uncertain.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from eureka_nacional_experience import assertion, classify_experience
from eureka_nacional_findings import assess_finding, habilitating_sections

NEG, REQ, CONDITIONAL = "NEG_CONCLUSIVA", "EXIGENCIA", "NORMATIVA_CONDICIONAL"


def document(name, pages, *, complete=True):
    return {
        "document_id": name,
        "name": name,
        "extension": "pdf",
        "role": "primary",
        "role_hint": None,
        "role_source": "filename",
        "complete": complete,
        "fragments": [
            SimpleNamespace(
                text=text,
                source_locator={"page_number": page, "extraction_method": "native_pdf_text"},
            )
            for page, text in pages.items()
        ],
    }


def outcome(doc):
    classification = classify_experience([doc], inventory_complete=True)
    finding = assess_finding(classification, [doc], identifiers=[], human_reviews=[])
    return classification, finding


COCORNA = {
    9: "2.7 REQUISITOS DE PARTICIPACIÓN PARA LAS PERSONAS NATURALES Y JURÍDICAS.\n"
    "Las personas naturales deben aportar el registro único tributario y cédula de\n"
    "ciudadanía. Las personas jurídicas deben aportar individualmente el certificado de\n"
    "existencia y representación legal en original.",
    10: "2.8 IDIOMA DE PRESENTACIÓN DE LA OFERTA\n"
    "La oferta y sus documentos anexos deben redactarse en idioma castellano.\n"
    "2.9 RETIRO DE LA OFERTA\n"
    "Los oferentes podrán solicitar por escrito el retiro de su propuesta.\n"
    "REQUISITOS HABILITANTES.\n"
    "El proponente deberá anexar:\n"
    "• Persona natural: Cédula de ciudadanía y RUT.\n"
    "• Persona jurídica: Certificado de existencia y representación legal (expedido\n"
    "con máximo 30 días de antelación) y RUT.\n"
    "• Certificación de pago de seguridad social y parafiscales.\n"
    "• Paz y Salvo de Impuesto Municipal.\n"
    "• Carta de presentación de la oferta (Anexo 1)\n"
    "• Oferta Económica (Anexo 2)\n"
    "3.1 EXPERIENCIA\n"
    "Para este proceso no se exigirá experiencia dada su mínima cuantía.\n"
    "4. CRITERIOS DE SELECCIÓN Y DESEMPATE.\n"
    "Se seleccionará la oferta que cumpla con los requisitos y presente el menor precio.",
}

SABANALARGA = {
    2: "1.1. GENERALIDADES DE LA INVITACIÓN PÚBLICA\n"
    "En el documento se describen las condiciones jurídicas, financieras, técnicas, de "
    "experiencia y\neconómicas que los proponentes deben tener en cuenta para elaborar y "
    "presentar las ofertas.",
    4: "1. La Entidad Estatal debe señalar en la invitación a participar en procesos de mínima\n"
    "cuantía la información a la que se refieren los numerales 2, 3 Y 4 del artículo anterior, "
    "y la forma como el\ninteresado debe acreditar su capacidad jurídica y la experiencia "
    "mínima, si se exige esta última, y el\ncumplimiento de las condiciones técnicas exigidas.",
    5: "La Personería Municipal de Sabanalarga Casanare, está interesada en recibir propuestas "
    "para\ncontratar directamente con personas naturales o jurídicas, en consorcio o unión "
    "temporal que gocen\nde la capacidad técnica, administrativa, financiera y de experiencia "
    "para el ADQUISICIÓN DE\nMOBILIARIO, EQUIPOS TECNOLÓGICOS Y ELEMENTOS COMPLEMENTARIOS.",
    12: "• Cuando no se cumpla con los requerimientos jurídicos, financieros, de experiencia y "
    "técnicos\nmínimos exigidos en la presente invitación pública.",
    17: "CAPITULO III\n3. REQUISITOS HABILITANTES\n3.1 REQUISITOS HABILITANTES JURÍDICOS\n"
    "3.1.1 CARTA DE PRESENTACIÓN DE LA PROPUESTA\n"
    "El Proponente deberá allegar la carta de presentación de la propuesta de acuerdo con el "
    "modelo\nsuministrado, firmada por la persona natural o el representante legal.",
    22: "3.2. REQUISITOS TÉCNICOS HABILITANTES\n3.2.1 EXPERIENCIA DEL PROPONENTE\n"
    "Para el desarrollo de las actividades previstas se requiere contratar una persona natural, "
    "jurídica o en\nconsorcio o unión temporal, la cual no se exigirá experiencia dado el valor "
    "del objeto a contratar, se\nexige que el proponente tenga como actividad en el RUT los "
    "siguientes 4651 COMERCIO AL POR\nMAYOR DE COMPUTADORES, EQUIPO PERIFÉRICO Y PROGRAMAS DE "
    "INFORMÁTICA, 4659 COMERCIO AL\nPOR MAYOR DE OTROS TIPOS DE MAQUINARIA Y EQUIPO N.C.P Y EL "
    "4690 COMERCIO AL POR MAYOR NO\nESPECIALIZADO.\n"
    "3.3 REQUISITOS HABILITADORES FINANCIEROS\n"
    "No se requerirá verificación de la capacidad financiera del oferente.\n"
    "CAPITULO IV\n4. PROPUESTA ECONÓMICA",
}


# ---------------------------------------------------------------- clause level


@pytest.mark.parametrize(
    "clause",
    [
        "Para este proceso no se exigirá experiencia dada su mínima cuantía.",
        "Para el desarrollo de las actividades previstas se requiere contratar una persona "
        "natural, jurídica o en consorcio o unión temporal, la cual no se exigirá experiencia "
        "dado el valor del objeto a contratar, se exige que el proponente tenga como actividad "
        "en el RUT los siguientes 4651 COMERCIO AL POR MAYOR DE COMPUTADORES",
        "No se exigirá experiencia en los procesos de menor cuantía de la entidad.",
    ],
)
def test_procedure_words_and_other_subjects_do_not_cancel_a_waiver(clause):
    assert assertion(clause) == (NEG, "explicit_waiver")


@pytest.mark.parametrize(
    "clause",
    [
        "No se exigirá experiencia mínima adicional a la indicada en el numeral anterior.",
        "No se exige experiencia específica, se exige experiencia general en suministro de "
        "bienes similares.",
        "No se exige experiencia, sin embargo el proponente deberá acreditar dos contratos "
        "ejecutados con entidades públicas.",
        "No se exigirá experiencia mínima.",
        "No se requiere experiencia distinta a la acreditada en el RUP.",
    ],
)
def test_qualified_or_contradicted_waivers_are_never_read_as_waivers(clause):
    assert assertion(clause)[0] != NEG


@pytest.mark.parametrize(
    "clause",
    [
        "El proponente deberá acreditar experiencia contractual con dos contratos ejecutados.",
        "El oferente deberá acreditar experiencia en máximo tres (3) contratos ejecutados cuyo "
        "objeto sea el suministro de papelería.",
    ],
)
def test_real_requirements_stay_requirements(clause):
    assert assertion(clause)[0] == REQ


# ---------------------------------------------------------------- document level


def test_cocorna_waiver_in_full_context_is_a_formal_favorable():
    classification, finding = outcome(document("Invitación Cocorná", COCORNA))

    assert classification["status"] == "no_experience_required"
    assert classification["reason"] == "explicit_waiver_with_document_coverage"
    waiver = [e for e in classification["evidence"] if e["assertion_type"] == NEG]
    assert [e["page"] for e in waiver] == [10]
    assert finding["category"] == "confirmed"


def test_sabanalarga_waiver_is_distinguished_from_generic_mentions():
    classification, finding = outcome(document("Invitación Sabanalarga", SABANALARGA))

    types = {e["page"]: e["assertion_type"] for e in classification["evidence"]}
    assert types[22] == NEG
    assert {types[p] for p in (2, 4, 5, 12)} == {CONDITIONAL}  # generic, never decisive
    assert classification["status"] == "no_experience_required"
    assert finding["category"] == "confirmed"


def test_a_waiver_under_the_experience_heading_is_not_an_experience_requirement():
    # The habilitating list mentions experience solely to waive it.
    doc = document(
        "Invitación",
        {
            10: "REQUISITOS HABILITANTES.\nEl proponente deberá anexar:\n"
            "• Persona natural: Cédula de ciudadanía y RUT.\n"
            "• Paz y Salvo de Impuesto Municipal.\n"
            "• Carta de presentación de la oferta (Anexo 1)\n"
            "3.1 EXPERIENCIA\n"
            "Para este proceso no se exigirá experiencia dada su mínima cuantía."
        },
    )
    sections = habilitating_sections(doc)
    _, finding = outcome(doc)

    assert sections
    assert all("experiencia" not in s["experience_terms"] for s in sections)
    assert finding["category"] != "experience_indications"


def test_a_real_contradiction_on_experience_stays_uncertain():
    pages = {
        **COCORNA,
        11: "4.1 DOCUMENTOS ADICIONALES\nEl proponente deberá acreditar experiencia contractual "
        "con dos contratos ejecutados cuyo objeto sea el suministro de papelería.",
    }
    classification, finding = outcome(document("Invitación contradictoria", pages))

    assert classification["status"] == "experience_ambiguous"
    assert classification["reason"] == "conflicting_clauses"
    assert finding["category"] not in {"confirmed", "priority_review"}


def test_a_listed_experience_requirement_keeps_its_indication():
    pages = {
        10: "REQUISITOS HABILITANTES\n• Certificado de existencia y representación legal.\n"
        "• RUT.\n• Certificaciones de experiencia en contratos similares.\n"
        "4. CRITERIOS DE SELECCIÓN",
    }
    sections = habilitating_sections(document("Invitación", pages))

    assert any(s["experience_terms"] for s in sections)


def test_partial_reading_with_a_waiver_is_never_a_formal_absence():
    classification, finding = outcome(document("Invitación Cocorná", COCORNA, complete=False))

    assert classification["status"] == "not_resolved"
    assert finding["category"] == "priority_review"  # favorable candidate for human review
