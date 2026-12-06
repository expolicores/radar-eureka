"""Contextual, deterministic experience assertions and conservative process decisions."""

import re
from itertools import pairwise

from spike_licitaciones_info import normalized

NUMBER_PREFIX = re.compile(r"^(?:(?:\d+(?:[.-]\d+)*)(?:[.\s_):–-]+|$))+")
PRIMARY = re.compile(
    r"\b(?:invitacion|inv\s*mc|pliegos?|condiciones definitivas|terminos de referencia|"
    # Documents that govern participation: requirements and how offers are submitted.
    r"(?:condiciones|reglas)(?: generales)? (?:de|para)(?: la)? participacion|"
    r"condiciones(?: generales)? (?:de|para)(?: la)? presentacion de "
    r"(?:las )?(?:ofertas|propuestas))\b"
)
AMENDMENT = re.compile(
    r"\b(?:adendas?|modificaciones?|modificacion|aclaraciones?|aclaracion|enmiendas?)\b"
)
SUPPORT = re.compile(
    r"\b(?:estudios? previos?|anexos?|requisitos?|especificaciones|ficha tecnica|reglamento)\b"
)
EXCLUDED = re.compile(
    r"^(?:acta (?:de cierre|de liquidacion|de entrega|de inicio)|contrato (?:firmado|suscrito)|"
    r"poliza|liquidacion|informe de evaluacion|proyecto (?:de )?pliego|borrador|"
    r"cotizaciones?\b|cotizacion\b|proforma\b)"
)
EXPERIENCE = re.compile(r"\bexperiencia\b")
# Product descriptions («una cómoda experiencia de asiento») use the word without any
# obligation of the bidder; such mentions alone never make a clause about experience.
PRODUCT_EXPERIENCE = re.compile(
    r"\buna (?:comoda|agradable|optima|excelente|placentera) experiencia\b|"
    r"\bexperiencia de (?:asiento|uso|usuario|navegacion|juego|visualizacion|escritura|"
    r"sonido|audio|lectura)\b|"
    r"\buna experiencia de [a-z]+ mas (?:comoda|agradable|fluida|placentera)\b"
)
EXPERIENCE_HEADING = re.compile(
    r"^(?:requisito(?:s)?(?: habilitante)? de |acreditacion de (?:la )?)?experiencia"
    r"(?: (?:contractual|minima|requerida|habilitante|del (?:oferente|proponente)))*$"
)
SCOPE = re.compile(
    r"\b(?:proponentes?|oferentes?|licitantes?|experiencia contractual|experiencia habilitante|"
    r"contratos? ejecutados?|requisito habilitante)\b"
)
OTHER_CONTEXT = re.compile(
    r"\b(?:del (?:personal|fabricante|equipo humano|profesional|director|coordinador)|"
    r"de (?:los (?:profesionales|tecnicos)|la empresa fabricante)|desempates?|"
    r"puntajes?|puntuacion|ponderacion|evaluad[ao] con puntos|"
    r"factor de calificacion|criterio de evaluacion)\b"
)
# Statutory tie-break criteria (Ley 2069 de 2020, art. 35): a protected member of a plural
# bidder must contribute a share of the accredited experience. That share is a tie-break
# condition, never a habilitating requirement of the bidder.
PREFERENCE_SHARE = re.compile(
    r"\b(?:mipymes?|cooperativa|asociacion mutual|madre cabeza de familia|"
    r"reincorporacion|reintegracion|discapacidad|victimas? de violencia)\b.{0,250}"
    r"\baport[a-z ]{1,35}.{0,110}\bde la experiencia\b.{0,45}\bacreditada en la oferta\b"
)
# The same statutory tie-break written without naming the protected subject: a member of a
# plural bidder contributing «el veinticinco por ciento (25 %) de la experiencia».
TIEBREAK_SHARE = re.compile(
    r"\b(?:integrantes?|miembros?)\b.{0,250}\baport[a-z ]{1,35}.{0,20}"
    r"\bveinticinco por ciento\b.{0,15}\bde la experiencia\b"
)
NEGATIVE = re.compile(
    # Singular and plural verbs: «no se exige experiencia», «no se exigen experiencia, …».
    r"\b(?:no se (?:exigen?|exigiran?|requieren?|requeriran?|solicitan?|solicitaran?)"
    r"(?: acreditar)?|"
    r"no (?:se )?debe(?:ra)? acreditar|no sera necesario acreditar)"
    r"\s+(?:de\s+)?(?:(?:la|una|ninguna)\s+)?experiencia\b|"
    r"\bexperiencia(?: contractual| habilitante)?(?: del (?:proponente|oferente))?"
    r"\s+no (?:aplica|(?:es|sera) (?:un )?requisito(?: habilitante)?)\b"
)
SHORT_NEGATIVE = re.compile(r"^(?:no aplica|no se (?:exigen?|requieren?|solicitan?))\s*[.!]?$")
POSITIVE = re.compile(
    r"\b(?:debe(?:ra|ran)?\s+(?:acreditar|certificar|demostrar|presentar|contar con)|"
    r"se (?:exige|exigira|requiere|requerira)|requisito obligatori[ao]|"
    r"rige como requisito habilitante)\b"
)
DOUBLE_NEGATIVE = re.compile(
    r"\bno se (?:aceptaran|aceptan|admitiran|admiten) (?:las )?ofertas "
    r"que no acredit(?:en|an)\s+(?:(?:la|su)\s+)?experiencia\b"
)
# A waiver only fails when what remains of the clause is about experience itself: the waived
# experience is qualified («no se exige experiencia específica / mínima adicional») or another
# experience is still demanded («se exige experiencia general en…»). Words of the procedure
# («mínima cuantía», «menor cuantía») or demands on other subjects («se exige actividad en el
# RUT») never cancel it.
WAIVER_QUALIFIER = r"(?:minima|especifica|general|adicional|previa|diferente|distinta)"
PROCEDURE_AMOUNT = re.compile(r"\b(?:minima|menor) cuantia\b")
QUALIFIED_AFTER_WAIVER = re.compile(rf"^\s*(?:[a-z]+\s+)?{WAIVER_QUALIFIER}\b")
QUALIFIED_EXPERIENCE = re.compile(
    rf"\bexperiencia\s+(?:[a-z]+\s+)?{WAIVER_QUALIFIER}\b|\b{WAIVER_QUALIFIER}\s+(?:de\s+)?experiencia\b"
)
EXPERIENCE_OBJECT = re.compile(
    r"\b(?:experiencia|contratos?\s+(?:ejecutados?|celebrados?|terminados?|similares|"
    r"suscritos?|liquidados?)|certificaci(?:on|ones)\s+de\s+(?:experiencia|contratos?))\b"
)


def qualified_waiver(text, match):
    after = PROCEDURE_AMOUNT.sub(" ", text[match.end() :])
    rest = PROCEDURE_AMOUNT.sub(" ", NEGATIVE.sub(" ", text))
    return bool(QUALIFIED_AFTER_WAIVER.search(after) or QUALIFIED_EXPERIENCE.search(rest))


def experience_demand(rest):
    """A positive demand in the rest of the clause whose object is experience or contracts."""
    for demand in POSITIVE.finditer(rest):
        window = re.split(r"[.;:]\s", rest[demand.start() : demand.end() + 140], maxsplit=1)[0]
        if EXPERIENCE_OBJECT.search(window):
            return True
    return False


GENERAL_OR_HYPOTHETICAL = re.compile(
    r"\b(?:no (?:estan|estaran) obligadas|podra(?:n)? (?:exigir|establecer)|"
    r"si (?:la|el|se)|cuando (?:sea[n]?|se|resulte[n]?)|en caso de|si aplica)\b"
)
LIMITED_APPLICABILITY = re.compile(
    r"\b(?:lotes?|grupos?|segmentos?|excepto|salvo|siempre que|alternativamente|"
    r"para (?:la )?(?:inscripcion|registro|precalificacion|subsanacion))\b"
)
DEPENDENCY = re.compile(
    r"\b(?:reglamento interno(?: de contratacion)?|"
    r"(?:segun|conforme al|vease|consultar|remite a|se detallan en|establecidos en)"
    r".{0,40}\b(?:anexo|archivo|documento|numeral)\b)"
)
# A bare "reglamento interno" mention only governs the proponent's requirements when the
# clause is about them or names a contracting regime. Administrative mentions (spending
# authority, functions, delegation, supervision) are not documentary dependencies.
REGULATION_TOPIC = re.compile(
    r"\b(?:(?:reglamento interno|manual|estatuto)(?: interno)? de contratacion|"
    r"se (?:rige|rigen|regira|regiran|regia|regian)|regid[oa]s? por|"
    r"regimen (?:especial|propio)|requisitos?|verificacion(?:es)?|"
    r"seleccion (?:del|de) contratista|proceso de seleccion|modalidad de seleccion)\b"
)
NUMBERED_SECTION = re.compile(r"^\d+(?:[.-]\d+)*[.\s_):–-]+")
GENERAL_EXPERIENCE_SECTION = re.compile(
    r"^experiencia (?:general|especifica|habilitante)(?: del (?:proponente|oferente))?"
    r"(?: \(admisible/no admisible\))?$"
)
BIDDER_SECTION = re.compile(
    r"^(?:\d+(?:[.-]\d+)*[.)]*\s*)?experiencia (?:del|de los) (?:proponentes?|oferentes?)"
    r"\s*[:.;\-–]*$"
)
LIMITED_SECTION = re.compile(
    r"\b(?:mipymes?|proponentes? plurales?|desempates?|lotes?|subsanacion)\b"
)
LIMITED_SUBJECT = re.compile(
    r"\b(?:en el caso de los|tratandose de|si (?:la oferta|el proponente) .{0,50})"
    r"\s+(?:consorcios|uniones temporales|proponentes? plurales?)\b|"
    r"\b(?:solo|unicamente|exclusivamente) (?:para|a) (?:las? |los? )?"
    r"(?:mipymes?|consorcios|uniones temporales|proponentes? plurales?)\b"
)
EXPERIENCE_IMPERATIVE = re.compile(
    r"^aportar como (experiencia (?:general|especifica))\s+"
    r"(?:un|una|dos|tres|\d+)(?: \(\d+\))? contratos?\b"
)
ENTITY_EXPERIENCE_REQUIREMENT = re.compile(
    r"\bla entidad (?:ha|a) determinado exigir al (?:proponente|oferente) "
    r"la acreditacion de (?:la )?experiencia\b"
)
DIFFERENTIAL_TABLE = "tamano acreditacion de experiencia"
DIFFERENTIAL_ROW = re.compile(
    r"^(?:micro,? pequenas y medianas empresas|grandes empresas) "
    r"el proponente debe anexar con su propuesta\b.{0,100}"
    r"\b(?:certificaci(?:on|ones)|copias?)\b.{0,65}\bcontratos?\b"
)
MINIMUM_PARTICIPATION_HEADING = "experiencia minima requerida para participar"
MINIMUM_HEADING_CONTRACTS = re.compile(
    rf"^{MINIMUM_PARTICIPATION_HEADING} \(minimo (?:un|dos|tres|\d+)"
    r"(?: \(\d+\))? contratos? cuyo objeto\b"
)
BIDDER_EXPERIENCE_FORM = re.compile(
    r"^experiencia del (?:proponente|oferente)\s*[-–]\s*formulario (?:no\.?|nro\.?)\s*\d+$"
)
CONTRACT_SUBMISSION = re.compile(
    r"^para acreditar la experiencia,? el (?:proponente|oferente) "
    r"debe(?:ra)? aportar.{0,80} contratos? ejecutados?\b"
)
CERTIFY_EXECUTED_CONTRACTS = re.compile(
    r"^certificar experiencia en maximo .{0,75} certificaciones de contratos ejecutados\b"
)
EVIDENCE_FROM_TABLE = re.compile(
    r"^el (?:proponente|oferente) debe(?:ra)? aportar evidencias de experiencia\b"
    r".{0,160}\btabla anterior\b"
)
OFFER_EXPERIENCE_CERTIFICATES = re.compile(
    r"^(?:el (?:proponente|oferente) )?debe(?:ra|ran)? (?:anexar|presentar) "
    r".{0,60}\b(?:en su oferta|con su propuesta) (?:minimo|maximo) "
    r"(?:un[oa]?|dos|tres|\d+)(?: \(\d+\))? certificaciones? de experiencia"
    r"(?: o acta de liquidacion,?)? (?:sobre|de) contratos? ejecutados?"
    r".{0,40}\b(?:cuyo objeto|cuy[oa]s? actividades)\b"
)
# Under an experience heading, a subject-less mandate whose object is a number of experience
# certifications or executed contracts: «Deberá anexar mínimo una (1) certificación de
# experiencia o actas de liquidación de contratos celebrados…». Only read as a requirement
# together with a non-compliance consequence in the same document (EXPERIENCE_CONSEQUENCE).
SECTION_CONTRACT_MANDATE = re.compile(
    r"^(?:el (?:proponente|oferente) )?debe(?:ra|ran)? "
    r"(?:anexar|aportar|allegar|adjuntar|presentar|acreditar) "
    r"(?:(?:como )?minimo |al menos )?(?:un[oa]?|dos|tres|cuatro|cinco|\d+)(?: \(\d+\))? "
    r"(?:certificaci(?:on|ones) de (?:experiencia|contratos?)|"
    r"contratos? (?:celebrados?|ejecutados?|terminados?|liquidados?))\b"
)
# Consequence of not meeting the experience requirement: the offer does not qualify.
EXPERIENCE_CONSEQUENCE = re.compile(
    r"\b(?:(?:el )?(?:no cumplimiento|incumplimiento)(?: (?:del|de los|de la))? "
    r"(?:requisitos?|exigencias?) (?:habilitantes? )?de (?:la )?experiencia|"
    r"si el (?:proponente|oferente) no acredita (?:la |su )?experiencia(?: minima)?)\b"
    r"(?P<gap>.{0,120}?)"
    r"\b(?:no cumple|rechaz[a-z]*|no habilitad[ao]s?|no (?:sera|seran) habilitad[ao]s?|"
    r"inadmisibles?|no admisibles?|descalificad[ao]s?)\b"
)
CONSEQUENCE_CANCELLED = re.compile(
    r"\bno (?:dara|daran|sera|seran|generara|implicara|conllevara|constituye|constituira)\b|"
    r"\b(?:cuando|si) (?:se exija|sea exigid[ao]|aplique)\b"
)
NUMBERED_INVITATION = re.compile(
    r"^invitacion publica n(?:o\.?|[\u00b0\u00ba])?\s*\d+.{0,24}\b20\d{2}\b"
)
BIDDER_MANDATE = re.compile(
    r"\b(?:el|los) (?:proponentes?|oferentes?|licitantes?) "
    r"debe(?:ra|ran)? (?:aportar|acreditar|demostrar|certificar) "
    r"(?:(?:su|la|una) )?experiencia\b"
)
# The bidder must attach executed contracts or their certifications (in a clause about
# experience): «el proponente deberá anexar copia de dos (2) contratos ejecutados…».
BIDDER_CONTRACT_SUBMISSION = re.compile(
    r"\b(?:el|los) (?:proponentes?|oferentes?) debe(?:ra|ran|n)? "
    r"(?:anexar|aportar|allegar|adjuntar|presentar)\b.{0,90}"
    r"\b(?:contratos?|certificaciones? de (?:contratos?|cumplimiento|experiencia))\b"
)
PASSIVE_BIDDER_MANDATE = re.compile(
    r"\b(?:la )?experiencia(?: (?:minima|general|especifica|habilitante|contractual))? "
    r"del (?:proponente|oferente|licitante) se (?:acreditara|demostrara) "
    r"(?:en |con |mediante |a traves de )(?:[a-z]{1,8} ){0,3}"
    r"(?:\(\s*\d+\s*\) |\d+ )?contratos? (?:debidamente )?(?:ejecutados?|finalizados?)\b"
)
OCR_CONTEXTUAL_MANDATE = re.compile(
    r"\bdebera aportar su experiencia especifica,? verificable,? "
    r"relacionada con el objeto (?:a contratar|del contrato)\b"
)
BIDDER_CHECKLIST = re.compile(
    r"^\s*\d+\s*[.)-]\s*experiencia del (?:proponente|oferente)\b[^\n]*\n"
    r"\s*\d+\s*[.)-]\s*certificad[oa]s? (?:que acrediten experiencia|de experiencia)\b",
    re.M,
)
NON_BIDDER_ACTOR = re.compile(
    r"\b(?:el|la|los|las) (?:entidad|contratante|contratista|fabricante|supervisor|"
    r"interventor|personal|profesionales?|tecnicos?|representante legal|subcontratista|"
    r"equipo humano|proveedor(?:es)?|distribuidor(?:es)?|empleados?)\b[^.!?]{0,45}"
    r"\bdebe(?:ra|ran)?\b"
)
MANDATE_LIMITED = re.compile(
    r"\b(?:de ser (?:el caso|aplicable)|solo (?:si|cuando|para)|"
    r"(?:para|respecto de|tratandose de) (?:los? |las? )?"
    r"(?:mipymes?|proponentes? plurales?|consorcios?|uniones temporales))\b"
)
ACCREDITATION_METHOD = re.compile(
    r"^(?:para (?:efectos de )?acreditar (?:la |su )?experiencia|"
    r"(?:dicha|la) experiencia se (?:acreditara|demostrara) mediante (?:certificados?|"
    r"certificaciones?|copias?))\b"
)
NON_GOVERNING_TITLE = re.compile(
    r"^(?:analisis (?:del|de) (?:el )?sector|estudios? (?:del|de) (?:el )?sector|cdp|"
    r"certificados? de disponibilidad presupuestal|paa|plan anual de adquisiciones|bpin)\b"
)
# Selection order only (never coverage or classification): administrative support titles.
ADMINISTRATIVE_TITLE = re.compile(
    r"\b(?:cdp|certificados? de disponibilidad presupuestal|disponibilidad presupuestal|"
    r"registro presupuestal|paa|plan anual de adquisiciones|bpin|banco de proyectos|"
    r"(?:analisis|estudios?) (?:del|de) (?:el )?sector)\b"
)
# Asymmetric rule for «experiencia exigida» only. A pending document that is clearly
# administrative (budget, planning, market or committee paperwork) cannot set nor waive a
# habilitating requirement, so it does not block a requirement read in a complete governing
# document. It never relaxes «no exige experiencia», which still needs every document.
PENDING_ADMINISTRATIVE = re.compile(
    r"\b(?:s?cdp\w*|cpd|certificados? (?:de )?disponibilidad|disponibilidad presupuestal|"
    r"dispinibulidad presupuestal|registro presupuestal|paa|plan anual|bpin\w*|bipin\w*|bppim|"
    r"bpidp|banco de proyectos|mga|fichaautomatica\w*|estudios? de (?:mercado|precios)|"
    r"(?:analisis|estudios?) (?:del|de) (?:el )?sector|s?cotizaci(?:on|ones)|cot|"
    r"cuadro comparativo|comparativo|promedio|presupuesto(?: oficial)?|ppto|matriz de ries\w*|"
    r"certifica(?:do|cion) (?:de )?(?:paa|pai|necesidad|registro|estudio de mercado)|"
    r"certifiacion de necesidad|solicitud de (?:la )?necesidad|memorando|concepto\w*|"
    r"designacion|comi?e?te evaluador|comiete evaluador|comite de orden publico|elegibilidad|"
    r"viabilidad|convocatoria a veedurias|imagen ref|oferta comercial|composicion accionaria|"
    r"compromiso anticorrupcion|seguridad social|autorizacion|declaracion de origen|"
    r"unificado (?:bpin|cdp))\b"
)
# Pending documents that may change what governs: amendments, answers, notices, limitations.
PENDING_MAY_GOVERN = re.compile(
    r"\b(?:adendas?|modificaci\w+|aclaraci\w+|respuestas?|observaciones|limitaci\w+|errata|"
    r"aviso|avisos)\b"
)
# A support document named after requirements may itself set them.
PENDING_SUPPORT_WITH_REQUIREMENTS = re.compile(
    r"\b(?:requisitos?|habilitantes?|experiencia|condiciones)\b"
)
# A draft of the call is not the definitive governing document.
DRAFT_GOVERNING = re.compile(r"\b(?:proyecto (?:de )?(?:invitacion|pliego)|borrador)\b")
# Seniority of the bidder («siete años contados desde la matrícula», «existencia igual o
# mayor a un año») is not contractual experience.
SENIORITY_REQUIREMENT = re.compile(
    r"\b(?:fecha de (?:matricula|constitucion)|certificado de existencia y representacion|"
    r"existencia (?:igual o )?(?:mayor|superior)|anos? de (?:constitucion|existencia))\b"
)
CONTRACTUAL_OBJECT = re.compile(r"\b(?:contratos?|certificaci(?:on|ones)|actas? de liquidacion)\b")


def pending_category(document):
    """Why a pending document blocks (or not) the asymmetric «experiencia exigida» rule."""
    title = " ".join(document_title(document["name"]).split())
    role = document.get("role")
    if role in {"primary", "amendment"} or document.get("role_hint") == "primary":
        return "rector_o_adenda"
    if PENDING_MAY_GOVERN.search(title):
        return "posible_adenda_o_aviso"
    if PREVIOUS_STUDIES.search(title):
        # Support by function: the call governs; recorded as an unverified residual risk.
        return "estudios_previos"
    if role == "support" or re.match(
        r"^(?:anexo ?\d|caracteristicas tecnicas|ficha tecnica)", title
    ):
        if PENDING_SUPPORT_WITH_REQUIREMENTS.search(title):
            return "soporte_con_requisitos"
        return "soporte"
    if PENDING_ADMINISTRATIVE.search(title):
        return "administrativo"
    return "funcion_desconocida"


PREVIOUS_STUDIES = re.compile(
    r"\b(?:estudios?o?|documentos) (?:y documentos )?previos?\b|"
    r"^(?:es|ep)\b|\bestudio previo de conveniencia\b"
)
NON_BLOCKING_PENDING = {"administrativo", "soporte", "estudios_previos"}
# A «convocatoria» may be the governing call of special-regime purchases, but the word
# alone never makes a document governing: the name only gives a hint, which is confirmed
# when the read text sets habilitating requirements or how offers are submitted.
CONVOCATORIA_TITLE = re.compile(r"\bconvocatoria\b")
NOTICE_TITLE = re.compile(r"\baviso\b")
PARTICIPATION_CONTENT = re.compile(
    r"\b(?:requisitos? (?:minimos )?habilitantes?|"
    r"documentos? (?:de|que debe(?:ra)? contener|que deben acompanar|para) "
    r"(?:la |las )?(?:ofertas?|propuestas?)|"
    r"contenido de (?:la |las )?(?:ofertas?|propuestas?)|"
    r"condiciones (?:generales )?(?:de|para)(?: la)? participacion|"
    r"presentacion de (?:la |las )?(?:ofertas?|propuestas?))\b"
)
HABILITATING_CONTENT = re.compile(r"\brequisitos? (?:minimos )?habilitantes?\b")
# Entity quality-system header of a governing document and the concrete invitation it is.
GOVERNING_TEMPLATE_HEADER = re.compile(r"^formato (?:de )?(?:invitacion|pliego)\b")
PROCESS_INVITATION_ID = re.compile(
    r"^invitacion (?:publica )?(?:n(?:o\.?|[°º])|numero)\s*(?:[a-z]+\.?\s+){0,4}\d+"
)
TEMPLATE_CONFIRMATION_PAGES = 3
MANDATE_BASES = {
    "bidder_experience_mandate",
    "ocr_corroborated_bidder_mandate",
    "bidder_contract_submission",
}
DEPENDENCY_BASES = {"document_dependency", "requirement_with_document_dependency"}
CONTRACT_EVIDENCE = re.compile(r"\bcontratos?\b")
ADMISSIBILITY = re.compile(r"^acreditar experiencia\b.{0,180}\bcontratos?\b")
CONDITIONAL = "NORMATIVA_CONDICIONAL"
NEG = "NEG_CONCLUSIVA"
REQ = "EXIGENCIA"
OTHER = "OTRO"
ASSERTION_TYPES = (NEG, REQ, CONDITIONAL, OTHER)
STATUSES = ("experience_required", "no_experience_required", "experience_ambiguous", "not_resolved")


def document_title(name):
    return NUMBER_PREFIX.sub("", normalized(name).strip()).replace("_", " ").replace("-", " ")


def document_role(name):
    text = document_title(name)
    if EXCLUDED.search(text):
        return "excluded"
    if re.match(r"^(?:formatos?|formularios?)\b", text):
        return "support"
    if AMENDMENT.search(text):
        return "amendment"
    if PRIMARY.search(text):
        return "primary"
    if SUPPORT.search(text):
        return "support"
    return "unknown"


def document_role_hint(name, role):
    title = document_title(name)
    # The portal can truncate the title while retaining the reference/filename.
    if role == "unknown" and re.match(
        r"^(?:invitacionpublica|invitacio|invitac|inv\.? public[ao]?)\b", title
    ):
        return "primary"
    # A call («convocatoria») may govern participation; a notice («aviso») never does.
    if role == "unknown" and CONVOCATORIA_TITLE.search(title) and not NOTICE_TITLE.search(title):
        return "primary"
    return None


def governing_template_cover(first_page):
    """Quality-system header of a governing document («FORMATO INVITACIÓN PÚBLICA …,
    Código …») on a cover that names one concrete invitation («INVITACIÓN No. MC-…-2026»).

    Only a hint: blank annexes reuse that header, so the document becomes a possible
    governing document that its read content must confirm (never governing by the cover,
    never support by the header alone)."""
    titles = [document_title(line) for line in first_page.splitlines() if line.strip()][:12]
    return any(GOVERNING_TEMPLATE_HEADER.match(t) for t in titles[:3]) and any(
        PROCESS_INVITATION_ID.match(t) for t in titles
    )


def _confirm_template(entry, fragments):
    pages, first = set(), None
    for fragment in fragments:
        text = " ".join(normalized(fragment.text).split())
        page = fragment.source_locator.get("page_number")
        if PARTICIPATION_CONTENT.search(text):
            pages.add(page)
        match = HABILITATING_CONTENT.search(text)
        if match and first is None:
            first = (page, match.group())
    if first is None or len(pages) < TEMPLATE_CONFIRMATION_PAGES:
        return False
    entry.update(
        role="primary",
        role_hint=None,
        role_source="content_confirmed",
        role_evidence={
            "page": first[0],
            "phrase": first[1],
            "cover": "governing_template",
            "participation_pages": sorted(p for p in pages if p is not None),
        },
    )
    return True


def confirm_governing_by_content(entry, fragments):
    """Promote a hinted document to governing only when its read text sets habilitating
    requirements or offer-submission conditions. Records the page and phrase found.

    A hint taken from a template cover needs a stronger reading: habilitating requirements
    plus participation conditions on several pages (a blank annex may quote one phrase
    such as «carta de presentación de la oferta», never a whole call)."""
    if entry.get("role") != "unknown" or entry.get("role_hint") != "primary":
        return False
    if entry.get("role_source") == "cover_template":
        return _confirm_template(entry, fragments)
    for fragment in fragments:
        match = PARTICIPATION_CONTENT.search(" ".join(normalized(fragment.text).split()))
        if match:
            entry.update(
                role="primary",
                role_hint=None,
                role_source="content_confirmed",
                role_evidence={
                    "page": fragment.source_locator.get("page_number"),
                    "phrase": match.group(),
                },
            )
            return True
    return False


def document_priority(name, role, role_hint=None):
    text = normalized(name)
    if role == "primary":
        return (0, not bool(re.search(r"\b(?:definitiv[oa]|final|vigente)\b", text)))
    if role_hint == "primary":
        return (1, True)
    rank = {"amendment": 2, "support": 3, "unknown": 4, "excluded": 6}[role]
    if role == "unknown" and ADMINISTRATIVE_TITLE.search(document_title(name)):
        # Administrative support (CDP, PAA, BPIN, sector analysis) never displaces an
        # unidentified document that may govern participation.
        rank = 5
    return (rank, "habilitante" not in text)


def document_cover_metadata(first_page):
    # Cover cues are auditable and never imply that an amendment supersedes another version.
    cover_lines = [line.strip() for line in first_page.splitlines() if line.strip()][:12]
    lines = cover_lines[:8]
    heading = " ".join(normalized(" ".join(lines)).split())
    marker = re.search(
        r"\b(?:definitiv[oa]|version final|vigente|borrador|proyecto (?:de )?pliego)\b", heading
    )
    date = re.search(
        r"\bfecha(?: de (?:publicacion|expedicion|emision))?\s*:\s*"
        r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})\b",
        heading,
    )
    role = next((document_role(line) for line in lines if document_role(line) == "excluded"), None)
    titles = list(map(document_title, lines))
    cover_titles = [*titles, *(f"{a} {b}" for a, b in pairwise(titles))]
    if role is None and any(
        re.match(
            r"^(?:solicitud de informacion a proveedores|aviso de (?:la )?convocatoria)\b", title
        )
        for title in cover_titles
    ):
        role = "excluded"
    if role is None:
        for line in titles:
            compact = re.sub(r"\s+", "", line)
            if re.match(
                r"^(?:estudios? previos?|formatos?|formularios?)\b", line
            ) or compact.startswith("estudiosprevios"):
                role = "support"
                if (
                    re.match(r"^formato invitacion publica\b", line)
                    and any(NUMBERED_INVITATION.match(title) for title in titles)
                    and any(
                        document_title(cover_line).startswith("objeto:")
                        for cover_line in cover_lines
                    )
                ):
                    role = "primary"
                break
            if re.match(
                r"^(?:invitacion|pliego(?: de condiciones)?)\b", line
            ) or compact.startswith("invitacionpublica"):
                role = "primary"
                break
    return role, {
        "version_marker": marker.group() if marker else None,
        "labeled_date": date[1] if date else None,
    }


def normalized_for_matching(clause, method=None):
    text = " ".join(normalized(clause).split())
    text = re.sub(r"\bap ort", "aport", text)
    text = re.sub(r"\bacredita r(?=\s+(?:(?:la|su)\s+)?experiencia\b)", "acreditar", text)
    if method == "ocr_text":
        # Repair narrow OCR confusions without changing the polarity token.
        text = re.sub(r"\bexperienc[1l]a\b", "experiencia", text)
        text = re.sub(r"\brequ[1l]ere\b", "requiere", text)
    return text


def experience_consequence(text, method=None):
    """First non-compliance consequence of the experience requirement in a page, as the
    normalized phrase, or None. A negated («no dará lugar a…») or hypothetical («cuando se
    exija») consequence does not count."""
    page = normalized_for_matching(text, method)
    for match in EXPERIENCE_CONSEQUENCE.finditer(page):
        if not CONSEQUENCE_CANCELLED.search(match.group("gap")):
            return match.group()
    return None


def assertion(
    clause,
    *,
    heading=None,
    section=None,
    immediate=False,
    method=None,
    bidder_checklist=False,
    consequence=False,
):
    text = normalized_for_matching(clause, method)
    experience = bool(EXPERIENCE.search(PRODUCT_EXPERIENCE.sub(" ", text)))
    section_text = normalized_for_matching(section or "", method)
    if (
        heading == "differential_experience_table"
        and DIFFERENTIAL_ROW.search(text)
        and not re.search(r"\bno\b", text)
    ):
        return REQ, "differential_experience_requirement"
    # Statutory tie-break shares are another criterion even inside plural-bidder sections;
    # they must never read as a restricted habilitating requirement.
    if experience and (PREFERENCE_SHARE.search(text) or TIEBREAK_SHARE.search(text)):
        return OTHER, "other_subject_or_criterion"
    if experience and (
        LIMITED_SUBJECT.search(text)
        or (
            GENERAL_EXPERIENCE_SECTION.search(section_text) is None
            and "experiencia" in section_text
            and LIMITED_SECTION.search(section_text)
        )
    ):
        return CONDITIONAL, "limited_applicability"
    if OTHER_CONTEXT.search(text) or PREFERENCE_SHARE.search(text) or heading == "other":
        return (OTHER, "other_subject_or_criterion") if experience else None
    dependency = DEPENDENCY.search(text)
    if dependency and (
        experience
        or "habilitante" in text
        or ("reglamento interno" in dependency.group() and REGULATION_TOPIC.search(text))
    ):
        return CONDITIONAL, "document_dependency"
    scoped_waiver = heading == "experience" and immediate and SHORT_NEGATIVE.fullmatch(text)
    scoped_requirement = (
        heading == "experience" and POSITIVE.search(text) and re.search(r"\bcontratos?\b", text)
    )
    if not (experience or scoped_waiver or scoped_requirement):
        return None
    if LIMITED_APPLICABILITY.search(text):
        return CONDITIONAL, "limited_applicability"
    if GENERAL_OR_HYPOTHETICAL.search(text):
        return CONDITIONAL, "general_or_hypothetical"
    # Requirement context and non-compliance consequence read together: a mandate to attach
    # experience certifications or executed contracts right under an experience heading,
    # and, in the same document, the offer does not qualify without that experience.
    if (
        consequence
        and heading == "experience"
        and SECTION_CONTRACT_MANDATE.search(text)
        and not LIMITED_SECTION.search(section_text)
        and not MANDATE_LIMITED.search(text)
        and not NON_BIDDER_ACTOR.search(text)
    ):
        return REQ, "experience_requirement_with_consequence"
    if (
        "admisible/no admisible" in section_text
        and GENERAL_EXPERIENCE_SECTION.search(section_text)
        and ADMISSIBILITY.search(text)
        and not re.search(r"\bno\b", text[: text.find("contrato")])
    ):
        return REQ, "explicit_bidder_requirement"
    if (
        GENERAL_EXPERIENCE_SECTION.fullmatch(section_text)
        and not re.search(r"\bno\b", text)
        and CONTRACT_EVIDENCE.search(text)
        and (EXPERIENCE_IMPERATIVE.search(text) or ENTITY_EXPERIENCE_REQUIREMENT.search(text))
    ):
        return REQ, "explicit_bidder_requirement"
    if (
        heading == "minimum_participation_experience"
        and MINIMUM_HEADING_CONTRACTS.search(text)
        and not re.search(r"\bno\b", text)
    ):
        return REQ, "minimum_experience_in_heading"
    mandate = BIDDER_MANDATE.search(text) or PASSIVE_BIDDER_MANDATE.search(text)
    # A negation after the mandate («…cuyo valor no sea inferior…», «No se aceptarán
    # copias…») qualifies it; only a negation before it can cancel it.
    if mandate and not re.search(r"\bno\b", text[: mandate.start()]):
        if MANDATE_LIMITED.search(text):
            return CONDITIONAL, "limited_applicability"
        if NON_BIDDER_ACTOR.search(text):
            return CONDITIONAL, "scope_or_obligation_unclear"
        return REQ, "bidder_experience_mandate"
    if not re.search(r"\bno\b", text):
        contextual = (
            method == "ocr_text"
            and heading == "experience"
            and immediate
            and bidder_checklist
            and OCR_CONTEXTUAL_MANDATE.search(text)
        )
        if contextual:
            if MANDATE_LIMITED.search(text):
                return CONDITIONAL, "limited_applicability"
            if NON_BIDDER_ACTOR.search(text):
                return CONDITIONAL, "scope_or_obligation_unclear"
            return REQ, "ocr_corroborated_bidder_mandate"
        if OFFER_EXPERIENCE_CERTIFICATES.search(text):
            return REQ, "mandatory_offer_certificates"
        if section_text == "condiciones de experiencia" and CONTRACT_SUBMISSION.search(text):
            return REQ, "explicit_bidder_requirement"
        if heading == "lettered_experience" and CERTIFY_EXECUTED_CONTRACTS.search(text):
            return REQ, "explicit_bidder_requirement"
        if heading == "experience" and EVIDENCE_FROM_TABLE.search(text):
            return REQ, "requirement_with_document_dependency"
    if scoped_waiver:
        return NEG, "heading_scoped_waiver"
    if DOUBLE_NEGATIVE.search(text):
        return REQ, "offer_rejected_without_experience"
    match = NEGATIVE.search(text)
    if (
        match
        and not re.search(r"\bno\b", text[: match.start()])
        and not qualified_waiver(text, match)
        and not experience_demand(NEGATIVE.sub(" ", text))
    ):
        return NEG, "explicit_waiver"
    submission = BIDDER_CONTRACT_SUBMISSION.search(text)
    if (
        submission
        and not re.search(r"\bno\b", text[: submission.start()])
        and not NON_BIDDER_ACTOR.search(text)
        and not MANDATE_LIMITED.search(text)
        and not (POSITIVE.search(text) and not re.search(r"\bno\b", text) and SCOPE.search(text))
    ):
        # Only where the clause would otherwise stay unclear; recognized requirements keep
        # their earlier basis.
        return REQ, "bidder_contract_submission"
    if NON_BIDDER_ACTOR.search(text) or ACCREDITATION_METHOD.search(text):
        return CONDITIONAL, "scope_or_obligation_unclear"
    if (
        POSITIVE.search(text)
        and not re.search(r"\bno\b", text)
        and (SCOPE.search(text) or heading == "experience")
    ):
        return REQ, "explicit_bidder_requirement"
    return CONDITIONAL, "scope_or_obligation_unclear"


def clause_rule(clause):
    result = assertion(clause)
    return result[0] if result else None


def page_clauses(text, method=None, *, page=None, inherited_section=None):
    heading = None
    heading_text = None
    lines = []
    clauses_found = []
    section = inherited_section

    def flush():
        clauses = re.split(r"(?<=[.;!?])\s+(?=[A-ZÁÉÍÓÚÑ])", " ".join(lines))
        for i, clause in enumerate(clauses):
            if clause:
                clauses_found.append((clause, heading, heading_text, i == 0, section))

    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        line_text = normalized_for_matching(line, method)
        if line_text == DIFFERENTIAL_TABLE:
            flush()
            section = (line, page)
            heading = "differential_experience_table"
            heading_text = line
            lines = []
            continue
        if (imperative := EXPERIENCE_IMPERATIVE.match(line_text)) and not (
            section and LIMITED_SECTION.search(normalized(section[0]))
        ):
            flush()
            section = (imperative[1], page)
            heading = heading_text = None
            lines = [line]
            continue
        stripped = NUMBER_PREFIX.sub("", line)
        if re.fullmatch(r"[a-z]\. experiencia\.?", line_text):
            flush()
            section = (line, page)
            heading = "lettered_experience"
            heading_text = line
            lines = []
            continue
        if NUMBERED_SECTION.match(line) and BIDDER_EXPERIENCE_FORM.fullmatch(
            normalized_for_matching(stripped, method)
        ):
            flush()
            section = (stripped, page)
            heading = "experience"
            heading_text = stripped
            lines = []
            continue
        title, parenthesis, _ = stripped.partition("(")
        if (
            parenthesis
            and NUMBERED_SECTION.match(line)
            and normalized_for_matching(title, method) == MINIMUM_PARTICIPATION_HEADING
            and not (section and LIMITED_SECTION.search(normalized(section[0])))
        ):
            flush()
            section = (title.strip(), page)
            heading = "minimum_participation_experience"
            heading_text = section[0]
            lines = [stripped]
            continue
        label, separator, body = stripped.partition(":")
        clean_label = normalized_for_matching(label, method).rstrip(".")
        # Some native/OCR outputs retain the title and response on the same line.
        if not separator:
            inline = re.match(
                r"(?i)^(.+?)\s+(no aplica|no se requiere|no se exige)[.!]?$", stripped
            )
            if inline and EXPERIENCE_HEADING.fullmatch(normalized_for_matching(inline[1], method)):
                clean_label, body = normalized(inline[1]), inline[2]
        experience_header = bool(EXPERIENCE_HEADING.fullmatch(clean_label))
        section_header = (
            len(label) <= 95
            and not SHORT_NEGATIVE.fullmatch(normalized_for_matching(stripped, method))
            and label.isupper()
            and bool(re.search(r"[A-ZÁÉÍÓÚÑ]", label))
            and (stripped != line or separator or len(label.split()) <= 5)
        )
        general_section = GENERAL_EXPERIENCE_SECTION.fullmatch(clean_label)
        if experience_header or section_header or general_section:
            flush()
            if NUMBERED_SECTION.match(line) or general_section:
                section = (label, page)
            lines = [body.strip()] if body.strip() else []
            heading = (
                "experience"
                if experience_header
                else "other"
                if OTHER_CONTEXT.search(clean_label)
                else None
            )
            heading_text = (inline[1] if not separator and inline else label) if heading else None
        else:
            lines.append(line)
    flush()
    return clauses_found, section


def document_assertions(document):
    if document["role"] == "excluded":
        return
    fragments = document.get("fragments", ())
    checklist_pages = {
        fragment.source_locator.get("page_number")
        for fragment in fragments
        if fragment.source_locator.get("page_number")
        and BIDDER_CHECKLIST.search(normalized(fragment.text))
    }
    # Non-compliance consequences of the experience requirement, by page.
    consequences = {}
    for fragment in fragments:
        page = fragment.source_locator.get("page_number")
        if page and page not in consequences:
            found = experience_consequence(
                fragment.text, fragment.source_locator.get("extraction_method")
            )
            if found:
                consequences[page] = found
    previous_section = None
    for fragment in fragments:
        locator = fragment.source_locator
        method = locator.get("extraction_method")
        if str(locator.get("kind", "")).startswith("docx_"):
            method = "native_docx_text"
        page = locator.get("page_number")
        # Carry an explicit numbered/experience section only into the adjacent native page.
        inherited = (
            previous_section
            if method == "native_pdf_text"
            and page
            and previous_section
            and previous_section[1] in {page - 1, page}
            else None
        )
        clauses, section = page_clauses(
            fragment.text, method, page=page, inherited_section=inherited
        )
        if method == "native_pdf_text":
            previous_section = section
        # The consequence must close the same requirement: this page or the next one.
        consequence_page = next((p for p in (page, (page or 0) + 1) if p in consequences), None)
        for clause, heading, heading_text, immediate, context in clauses:
            section_label, section_page = context or (None, None)
            section_text = normalized_for_matching(section_label or "", method)
            result = assertion(
                clause,
                heading=heading,
                section=section_label,
                immediate=immediate,
                method=method,
                bidder_checklist=document["role"] == "primary" and bool(checklist_pages - {page}),
                consequence=consequence_page is not None,
            )
            if not result:
                continue
            kind, basis = result
            corroboration = (
                {"page": consequence_page, "excerpt": consequences[consequence_page]}
                if basis == "experience_requirement_with_consequence"
                else None
            )
            anchor = EXPERIENCE.search(normalized(clause)) or DEPENDENCY.search(normalized(clause))
            start = max(0, anchor.start() - 240) if anchor else 0
            yield {
                "assertion_type": kind,
                "basis": basis,
                "document_id": document["document_id"],
                "document": document["name"],
                "role": document["role"],
                "url": document.get("url"),
                "sha256": document.get("sha256"),
                "page": locator.get("page_number"),
                "locator": locator,
                "method": method,
                "heading": heading_text,
                "section": section_label,
                "section_page": section_page,
                "scope": (
                    "limited"
                    if basis in {"limited_applicability", "differential_experience_requirement"}
                    else "general_bidder"
                    if kind == REQ
                    and (
                        basis in MANDATE_BASES
                        or basis
                        in {
                            "minimum_experience_in_heading",
                            "mandatory_offer_certificates",
                            "experience_requirement_with_consequence",
                        }
                        or GENERAL_EXPERIENCE_SECTION.fullmatch(section_text)
                        or BIDDER_EXPERIENCE_FORM.fullmatch(section_text)
                        or BIDDER_SECTION.fullmatch(section_text)
                        or BIDDER_SECTION.fullmatch(
                            normalized_for_matching(heading_text or "", method)
                        )
                        or section_text == "condiciones de experiencia"
                        or heading == "lettered_experience"
                    )
                    and not LIMITED_SECTION.search(section_text)
                    else "unspecified"
                ),
                "excerpt": clause[start : start + 620],
                **({"corroboration": corroboration} if corroboration else {}),
            }


def classify_experience(documents, *, inventory_complete=True):
    evidence = [item for doc in documents for item in document_assertions(doc)]
    pending = [
        doc["document_id"] for doc in documents if doc["role"] != "excluded" and not doc["complete"]
    ]
    pending_ids = set(pending)
    primary_complete = any(doc["role"] == "primary" and doc["complete"] for doc in documents)
    credible = {doc["document_id"] for doc in documents if doc["complete"]}
    relevant = [item for item in evidence if item["role"] in {"primary", "amendment", "support"}]
    observed = {item["assertion_type"] for item in relevant if item["scope"] != "limited"}
    decisive = {
        item["assertion_type"]
        for item in relevant
        if item["role"] in {"primary", "amendment"}
        and item["document_id"] in credible
        and item["scope"] != "limited"
    }
    dependencies = [item for item in relevant if item["basis"] in DEPENDENCY_BASES]
    restricted = any(item["scope"] == "limited" for item in relevant)
    non_blocking = {
        doc["document_id"]
        for doc in documents
        if doc["role"] == "unknown"
        and not doc["complete"]
        and NON_GOVERNING_TITLE.search(document_title(doc["name"]))
    }
    governing_pending = any(
        doc["role"] in {"primary", "amendment", "unknown"}
        and not doc["complete"]
        and doc["document_id"] not in non_blocking
        for doc in documents
    )
    known_governing_pending = any(
        (doc["role"] in {"primary", "amendment"} or doc.get("role_hint") == "primary")
        and not doc["complete"]
        for doc in documents
    )
    applicable = [
        item
        for item in relevant
        if item["assertion_type"] == REQ
        and item["scope"] == "general_bidder"
        and item["role"] == "primary"
        and item["document_id"] in credible
    ]
    provisional = [
        item
        for item in relevant
        if item["assertion_type"] == REQ
        and item["basis"] in MANDATE_BASES
        and item["scope"] == "general_bidder"
        and item["role"] == "primary"
        and item["document_id"] not in credible
        and not any(
            doc["document_id"] != item["document_id"]
            and not doc["complete"]
            and (doc["role"] in {"primary", "amendment"} or doc.get("role_hint") == "primary")
            for doc in documents
        )
    ]
    conflict = {NEG, REQ} <= observed
    pending_review = [
        {
            "document_id": doc["document_id"],
            "document": doc["name"],
            "role": doc["role"],
            "category": pending_category(doc),
        }
        for doc in documents
        if doc["document_id"] in pending_ids
    ]
    asymmetric = asymmetric_requirement(
        documents,
        applicable,
        pending_review,
        observed=observed,
        restricted=restricted,
        dependencies=dependencies,
        primary_complete=primary_complete,
        inventory_complete=inventory_complete,
        known_governing_pending=known_governing_pending,
    )
    if conflict:
        status, reason = "experience_ambiguous", "conflicting_clauses"
    elif restricted and not applicable:
        status, reason = "experience_ambiguous", "limited_applicability"
    elif dependencies and observed.intersection({NEG, REQ}):
        status, reason = "experience_ambiguous", "unverified_document_dependency"
    elif REQ in decisive and primary_complete and inventory_complete and not governing_pending:
        status, reason = "experience_required", "explicit_bidder_requirement"
    elif NEG in decisive and primary_complete and inventory_complete and not pending:
        status, reason = "no_experience_required", "explicit_waiver_with_document_coverage"
    elif asymmetric["applies"]:
        status, reason = "experience_required", "explicit_requirement_administrative_pending"
    else:
        status = "not_resolved"
        if NEG in observed:
            reason = "favorable_requires_corroboration"
        elif REQ in observed:
            reason = "requirement_requires_corroboration"
        elif primary_complete:
            reason = "document_dependency" if dependencies else "no_decisive_clause"
        else:
            reason = "governing_documents_incomplete"

    if conflict:
        review, review_reason = "limited_or_ambiguous", "conflicting_clauses"
        review_evidence = [item for item in relevant if item["assertion_type"] in {NEG, REQ}]
    elif NEG in observed:
        review, review_reason = "explicit_favorable", reason
        review_evidence = [item for item in relevant if item["assertion_type"] == NEG]
    elif applicable and inventory_complete and not known_governing_pending and not dependencies:
        review = "explicit_requirement"
        review_reason = "general_bidder_clause_in_complete_primary"
        review_evidence = applicable
    elif provisional and inventory_complete and not dependencies and not restricted:
        review = "explicit_requirement"
        review_reason = "general_bidder_mandate_partial_primary"
        review_evidence = provisional
    elif restricted or (dependencies and REQ in observed):
        review, review_reason = "limited_or_ambiguous", reason
        review_evidence = [
            item
            for item in relevant
            if item["scope"] == "limited" or item["basis"] in DEPENDENCY_BASES
        ]
    elif primary_complete and REQ not in observed:
        review, review_reason = "documentary_silence", reason
        review_evidence = relevant
    else:
        review = "insufficient_evidence"
        review_reason = (
            "governing_coverage_pending"
            if applicable and (known_governing_pending or not inventory_complete)
            else "general_bidder_scope_unconfirmed"
            if REQ in observed
            else reason
        )
        review_evidence = relevant
    return {
        "status": status,
        "reason": reason,
        "review_category": review,
        "review_reason": review_reason,
        "review_evidence": review_evidence,
        "review_priority": {
            "explicit_favorable": 1,
            "documentary_silence": 2,
            "limited_or_ambiguous": 3,
            "insufficient_evidence": 4,
            "explicit_requirement": 5,
        }[review],
        "classification_method": "en01-contextual-v6",
        "inventory_complete": inventory_complete,
        "evidence": evidence,
        "pending_document_ids": pending,
        "document_coverage": {
            "complete_primary": primary_complete,
            "pending": [
                {"document_id": doc["document_id"], "document": doc["name"], "role": doc["role"]}
                for doc in documents
                if doc["document_id"] in pending_ids
            ],
            "non_governing_pending": [
                {"document_id": doc["document_id"], "document": doc["name"]}
                for doc in documents
                if doc["document_id"] in non_blocking
            ],
        },
        "dependencies": [
            {"document_id": item["document_id"], "page": item["page"], "excerpt": item["excerpt"]}
            for item in dependencies
        ],
        # Pending documents by category and why the asymmetric rule applied or not.
        "pending_review": pending_review,
        "asymmetric_requirement": asymmetric,
    }


def asymmetric_requirement(
    documents,
    applicable,
    pending_review,
    *,
    observed,
    restricted,
    dependencies,
    primary_complete,
    inventory_complete,
    known_governing_pending,
):
    """Whether an explicit, mandatory, general clause in a complete governing document may
    conclude «experiencia exigida» while only administrative or support documents remain
    unverified. Every unmet condition is listed; nothing here can conclude a waiver."""
    contractual = [
        item
        for item in applicable
        if CONTRACTUAL_OBJECT.search(normalized_for_matching(item["excerpt"]))
        and not SENIORITY_REQUIREMENT.search(normalized_for_matching(item["excerpt"]))
    ]
    governing = [doc for doc in documents if doc["role"] == "primary" and doc["complete"]]
    drafts = [
        doc["name"] for doc in governing if DRAFT_GOVERNING.search(document_title(doc["name"]))
    ]
    blocking = [p for p in pending_review if p["category"] not in NON_BLOCKING_PENDING]
    unmet = [
        name
        for name, ok in (
            ("rector_completo", primary_complete),
            ("inventario_completo", inventory_complete),
            ("clausula_general_contractual_en_rector_completo", bool(contractual)),
            ("rector_definitivo", not drafts),
            ("sin_dispensa_observada", NEG not in observed),
            ("sin_alcance_limitado", not restricted),
            ("sin_dependencia_documental", not dependencies),
            ("sin_rector_o_adenda_pendiente", not known_governing_pending),
            ("pendientes_solo_administrativos_o_soporte", not blocking),
        )
        if not ok
    ]
    return {
        "applies": not unmet,
        "unmet": unmet,
        "blocking": blocking,
        "non_blocking": [p for p in pending_review if p["category"] in NON_BLOCKING_PENDING],
        "residual_risks": [p for p in pending_review if p["category"] == "estudios_previos"],
        "clauses": [
            {"document_id": i["document_id"], "page": i["page"], "basis": i["basis"]}
            for i in contractual
        ],
    }
