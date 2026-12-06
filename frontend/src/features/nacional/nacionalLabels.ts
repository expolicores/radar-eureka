/** Motivos legibles; «no iniciado» nunca se confunde con un acceso fallido. */
export const pendingLabels: Record<string, string> = {
  no_iniciado: "Análisis documental aún no iniciado (puede avanzar automáticamente)",
  diferido_por_limite_del_lote: "Diferido por límite del lote",
  secop1_inventario_pendiente: "SECOP I: inventario pendiente (puede avanzar automáticamente)",
  requiere_adquisicion_asistida:
    "SECOP I inventariado: requiere adquisición asistida o aportar el rector",
  inventario_fallido: "Acceso documental fallido (inventario)",
  inventario_incompleto: "Inventario incompleto",
  rector_no_descargado: "Rector identificado, aún no descargado",
  documento_inaccesible: "Rector inaccesible: aporte el PDF para analizarlo",
  bloqueado_por_tamano: "Rector demasiado pesado para la descarga automática: aporte el PDF",
  sin_rector_identificado: "Sin documento rector identificado: revisión humana",
  analisis_pendiente: "Rector descargado, análisis pendiente",
  lectura_parcial: "Lectura parcial del rector",
  lectura_parcial_politica_vigente:
    "Lectura incompleta con la lectura completa vigente: revisión asistida o aporte un PDF legible",
  limite_operativo_del_lote: "Diferido por límite del lote",
  limite_de_seguridad_de_la_autorizacion: "Fuera del máximo de seguridad de una autorización",
  en_esta_autorizacion: "Incluido en esta autorización, al comienzo",
};

export const exclusionLabels: Record<string, string> = {
  procedimiento_preparatorio: "Procedimiento preparatorio",
  filtro_comercial: "Fuera del filtro comercial",
  cuantia_igual_o_superior_al_limite: "Cuantía igual o superior al límite",
};

export const budgetLabels: Record<string, string> = {
  eligible: "Cuantía elegible",
  over_limit: "Cuantía ≥ límite",
  unknown: "Cuantía por verificar",
};
