"""Nature and stage of a procurement procedure: can a bid be submitted? (offline, general).

Eureka only pursues real contracting procedures that accept offers. This module reads the
procedure itself (provider modality, the opening of its object and its provider status),
never the names of its documents: a real call that publishes a market study, a sector
analysis or quotations among its documents stays a candidate.

- ``preparatory``: requests for information (RFI), market soundings and consultations,
  stand-alone market studies, quotation requests to gather prices, and drafts that do not
  accept offers yet. Excluded with an explicit cause, never deleted.
- ``undetermined``: a market-study wording inside an otherwise contracting modality, or no
  modality at all. Kept visible for human review, without spending document resources.
- ``contracting``: everything else.

A separate check reads provider statuses that no longer accept offers (closed for replies,
awarded, signed, cancelled…), which close the process regardless of its deadline.
"""

import re

from spike_licitaciones_info import normalized


def _plain(value):
    return " ".join(re.findall(r"[a-z0-9]+", normalized(value or "")))


RFI_MODALITY = re.compile(
    r"\bsolicitud de informacion a (?:los )?proveedores\b|\b(?:sondeo|consulta) de mercado\b|"
    r"\bestudio de mercado\b"
)
# The object itself is the consultation (its opening words), or it states that its purpose
# is to build a market study, a sector analysis or a budget estimate.
CONSULTATION_OBJECT = re.compile(
    r"^(?:\d+\s+)?(?:estudio de mercado|sondeo de mercado|consulta de (?:mercado|precios)|"
    r"solicitud de (?:informacion|cotizacion(?:es)?|precios)|pre ?cotizacion(?:es)?|"
    r"cotizacion(?:es)?|rfi|request for information)\b|"
    r"\b(?:para|con el fin de|con el proposito de) (?:la |el )?(?:realizar |elaborar |adelantar |"
    r"construir |realizacion (?:de )?|elaboracion (?:de )?|construccion (?:de )?)?"
    r"(?:el |los |un )?(?:estudio de mercado|analisis del sector|estudios de mercado|"
    r"estimacion del presupuesto|presupuesto oficial estimado)\b"
)
DRAFT_STATUS = {"borrador"}
# Provider statuses after the reception of offers (SECOP I and II spellings).
NO_OFFERS_STATUS = {
    "closedforreplies",
    "awarded",
    "celebrado",
    "liquidado",
    "canceled",
    "cancelado",
    "adjudicado",
    "desierto",
    "terminado anormalmente despues de convocado",
}


def procedure_nature(process):
    """{'nature', 'reason', 'evidence'} for a stored process or a discovery row."""
    modality = _plain(process.get("modality"))
    obj = _plain(process.get("object"))
    status = _plain(process.get("provider_status"))
    if RFI_MODALITY.search(modality):
        return {
            "nature": "preparatory",
            "reason": "solicitud_de_informacion_o_estudio_de_mercado",
            "evidence": f"modalidad: {process.get('modality')}",
        }
    if status in DRAFT_STATUS:
        return {
            "nature": "preparatory",
            "reason": "borrador_sin_recepcion_de_ofertas",
            "evidence": f"estado del proveedor: {process.get('provider_status')}",
        }
    if match := CONSULTATION_OBJECT.search(obj):
        return {
            "nature": "undetermined",
            "reason": "objeto_de_consulta_en_modalidad_contractual"
            if modality
            else "objeto_de_consulta_sin_modalidad",
            "evidence": f"objeto: «{match.group()}»",
        }
    return {"nature": "contracting", "reason": None, "evidence": None}


def offers_closed_by_status(process):
    return _plain(process.get("provider_status")) in NO_OFFERS_STATUS
