"""Role of a read document: the quality-system header «FORMATO INVITACIÓN PÚBLICA» of one
numbered invitation is confirmed as governing by its read content, never by its name or
cover alone; real support documents, amendments and excluded documents keep their role.
Offline, synthetic fragments, no provider request."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eureka_nacional_en01 as en01
import eureka_nacional_experience as rules

# Cover of the Puerto Gaitán invitation (CO1.NTC.11322283), page 1 as extracted.
GAITAN_COVER = (
    "FORMATO INVITACIÓN PÚBLICA SELECCIÓN DE MÍNIMA CUANTÍA\n"
    "CONTRATACIÒN\n"
    "Código: SCO-FR-120 Versión: 01 Vigencia: 01/08/2025\n"
    "Página 1 de 37\n"
    "INVITACIÓN No. MC-SADR-120-2026\n"
    "PROCESO DE SELECCIÓN DE MÍNIMA CUANTÍA\n"
    "SE CONVOCA A TODAS LAS PERSONAS NATURALES Y JURÍDICAS QUE CUMPLAN CON LOS DOCUMENTOS\n"
    "LEGALES Y TÉCNICOS ESTABLECIDOS EN LA PRESENTE INVITACIÓN PARA QUE PRESENTEN OFERTA"
)
REGISTRADURIA_ANNEX = "FORMATO INVITACIÓN PÚBLICA VERSIÓN 0\nAnexo para diligenciar"


def page(number, text):
    return SimpleNamespace(
        text=text,
        source_locator={"page_number": number, "extraction_method": "native_pdf_text"},
    )


# Reading of a whole call: participation conditions on many pages, habilitating list.
CALL = [
    page(1, GAITAN_COVER + "\nCRONOGRAMA presentación de ofertas"),
    page(8, "10. PRESENTACIÓN DE LA PROPUESTA en SECOP II"),
    page(9, "13. REQUISITOS MÍNIMOS HABILITANTES 13.1 CAPACIDAD JURÍDICA"),
    page(11, "Documentos de la oferta y presentación de las ofertas"),
    page(12, "13.2 EXPERIENCIA MÍNIMA Deberá anexar mínimo una (1) certificación"),
]
# A blank annex with the same header quotes one participation phrase on one page.
ANNEX = [page(1, GAITAN_COVER + "\nANEXO 1 CARTA DE PRESENTACIÓN DE LA OFERTA")]


def entry(name, role=None):
    role = role or rules.document_role(name)
    return {
        "name": name,
        "role": role,
        "role_hint": rules.document_role_hint(name, role),
        "role_source": "filename",
    }


def cover_of(fragments):
    return "\n".join(f.text for f in fragments if f.source_locator["page_number"] == 1)


# ---------------------------------------------------------------- cover signal


def test_template_header_with_one_numbered_invitation_is_a_governing_template():
    assert rules.governing_template_cover(GAITAN_COVER)
    assert rules.governing_template_cover(
        "FORMATO INVITACIÓN PÚBLICA VERSIÓN 0\nINVITACIÓN PÚBLICA No. 04 DE 2026 - FRR."
    )
    assert rules.governing_template_cover("FORMATO PLIEGO DE CONDICIONES\nINVITACIÓN Nº 7 2026")


@pytest.mark.parametrize(
    "cover",
    [
        REGISTRADURIA_ANNEX,  # no concrete invitation
        "FORMATOS INVITACIÓN PÚBLICA\nINVITACIÓN No. MC-12-2026",  # forms annex (plural)
        "FORMATO DE EXPERIENCIA\nINVITACIÓN No. MC-12-2026",  # experience form
        "ESTUDIOS PREVIOS\nINVITACIÓN No. MC-12-2026",
        "INVITACIÓN No. MC-12-2026",  # no template header: the cover rules decide
        "Proceso\nOtro\nTítulo\nFORMATO INVITACIÓN PÚBLICA\nINVITACIÓN No. 3 2026",  # not a header
    ],
)
def test_other_covers_are_not_governing_templates(cover):
    assert not rules.governing_template_cover(cover)


def test_the_cover_rules_themselves_stay_unchanged():
    # Still «support» by cover: only the read content may confirm the template.
    assert rules.document_cover_metadata(GAITAN_COVER)[0] == "support"
    assert rules.document_cover_metadata(REGISTRADURIA_ANNEX)[0] == "support"


# ---------------------------------------------------------------- applied role


def test_puerto_gaitan_invitation_is_governing_by_its_read_content():
    document = entry("MC-SADR-120-2026 INVITACION PUBLICA")
    assert document["role"] == "primary"  # by name

    en01.apply_document_role(document, cover_of(CALL), CALL)

    assert document["role"] == "primary"
    assert document["role_hint"] is None
    assert document["role_source"] == "content_confirmed"
    assert document["role_evidence"]["page"] == 9
    assert document["role_evidence"]["phrase"] == "requisitos minimos habilitantes"
    assert document["role_evidence"]["cover"] == "governing_template"
    assert document["role_evidence"]["participation_pages"] == [1, 8, 9, 11]


def test_unnamed_document_with_the_template_cover_is_confirmed_the_same_way():
    document = entry("MC-SADR-120-2026")
    assert document["role"] == "unknown"
    en01.apply_document_role(document, cover_of(CALL), CALL)
    assert document["role"] == "primary"


def test_a_blank_annex_with_the_template_header_is_never_governing():
    document = entry("MC-SADR-120-2026 INVITACION PUBLICA")

    en01.apply_document_role(document, cover_of(ANNEX), ANNEX)

    # Neither governing nor support: a possible governing document still to be confirmed.
    assert document["role"] == "unknown"
    assert document["role_hint"] == "primary"
    assert document["role_source"] == "cover_template"


def test_participation_without_habilitating_requirements_is_not_enough():
    fragments = [f for f in CALL if f.source_locator["page_number"] != 9]
    document = entry("MC-SADR-120-2026 INVITACION PUBLICA")
    en01.apply_document_role(document, cover_of(fragments), fragments)
    assert document["role"] == "unknown"
    assert document["role_hint"] == "primary"


def test_registraduria_annex_without_a_concrete_invitation_stays_support():
    fragments = [page(1, REGISTRADURIA_ANNEX), *CALL[1:]]
    document = entry("Invitación pública")
    en01.apply_document_role(document, REGISTRADURIA_ANNEX, fragments)
    assert (document["role"], document["role_source"]) == ("support", "cover")


@pytest.mark.parametrize(
    ("name", "cover", "expected"),
    [
        # Real support documents stay support, whatever text they quote.
        ("ESTUDIOS PREVIOS", "ESTUDIOS PREVIOS\nINVITACIÓN No. MC-12-2026", "support"),
        ("Invitación pública", "ESTUDIOS PREVIOS\nPROCESO MC-12-2026", "support"),
        ("Formato experiencia", "FORMATO DE EXPERIENCIA\nINVITACIÓN No. MC-12-2026", "support"),
        ("01. Formatos INVITACIÓN PÚBLICA", GAITAN_COVER, "support"),
        # Amendments keep their precedence role.
        ("Adenda No. 1", GAITAN_COVER, "amendment"),
        # Excluded covers always win.
        ("Invitación pública", "AVISO DE CONVOCATORIA\nINVITACIÓN No. MC-12-2026", "excluded"),
        # A plain governing cover stays governing.
        ("Invitación pública", "INVITACIÓN PÚBLICA No. 04 DE 2026\nOBJETO: compra", "primary"),
    ],
)
def test_precedence_of_real_roles_is_kept(name, cover, expected):
    document = entry(name)
    fragments = [page(1, cover), *CALL[1:]]
    en01.apply_document_role(document, cover, fragments)
    assert document["role"] == expected


def test_a_later_reading_pass_keeps_the_confirmed_role():
    document = entry("MC-SADR-120-2026 INVITACION PUBLICA")
    en01.apply_document_role(document, cover_of(CALL), CALL)
    # An extension pass may carry only the pages it read now.
    en01.apply_document_role(document, GAITAN_COVER, [page(1, GAITAN_COVER)])
    assert (document["role"], document["role_source"]) == ("primary", "content_confirmed")
