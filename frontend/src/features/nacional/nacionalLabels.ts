/** Motivos legibles; «no iniciado» nunca se confunde con un acceso fallido. */
export const pendingLabels: Record<string, string> = {
  no_iniciado: "Pendiente — aún no iniciado",
  diferido_por_limite_del_lote: "Diferido por límite del lote",
  secop1_inventario_pendiente: "SECOP I: inventario pendiente",
  requiere_adquisicion_asistida: "SECOP I inventariado: requiere adquisición asistida",
  inventario_fallido: "Acceso documental fallido (inventario)",
  inventario_incompleto: "Inventario incompleto",
  rector_no_descargado: "Rector identificado, aún no descargado",
  documento_inaccesible: "Acceso documental fallido",
  bloqueado_por_tamano: "Bloqueado por tamaño",
  sin_rector_identificado: "Sin documento rector identificado",
  analisis_pendiente: "Rector descargado, análisis pendiente",
  lectura_parcial: "Lectura parcial del rector",
  limite_operativo_del_lote: "Diferido por límite del lote",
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
