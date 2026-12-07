import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../../api/client";
import { Badge, type BadgeTone } from "../../components/Badge";
import { formatBogotaNumericDateTime } from "../../lib/format";
import { money } from "../eureka/types";
import {
  nacionalApi,
  type FlowItem,
  type FlowPlan,
  type FlowRecord,
  type FlowScope,
} from "./nacionalApi";
import { pendingLabels } from "./nacionalLabels";

const reasonLabels: Record<string, string> = {
  ...pendingLabels,
  cuantia_igual_o_superior_al_limite: "Cuantía igual o superior al límite",
  revision_humana_registrada: "Ya tiene revisión humana",
  evidencia_documental_ya_disponible: "Ya tiene evidencia documental",
  cerrado: "Cerrado",
  secop1_requiere_adquisicion_asistida:
    "SECOP I: requiere adquisición asistida (inicio de sesión manual)",
  fuente_no_secop: "Fuente distinta de SECOP",
  fuera_del_alcance_comercial: "Fuera del alcance comercial",
  pendiente_antiguo_oculto: "Pendiente antiguo oculto por la limpieza (reversible)",
  lectura_parcial_sin_mas_documentos: "Lectura parcial sin documentos adicionales",
  analisis_pendiente_sin_plan: "Rector descargado, análisis pendiente",
  seleccion_manual_urgente: "Cierra en menos de 6 h: solo por selección urgente",
  fuente_no_autorizada: "Fuente no incluida en esta autorización",
  excede_los_lotes_autorizados: "Excede los lotes autorizados",
  ya_no_pendiente: "Ya no está pendiente (analizado o cerrado)",
};

const checkTitles: Record<string, string> = {
  edge: "Edge dedicado abierto (puerto 9232)",
  tabs: "Una sola pestaña, en Contratos",
  marker: "Sin marcador preventivo",
  preflight: "Sesión válida y perfil único configurado",
  session: "Consulta del listado aceptada hace menos de 15 minutos",
};

const stageLabels: Record<string, string> = {
  inventario: "Inventario → rector → análisis",
  rector: "Descarga del rector → análisis",
  lectura: "Nueva lectura completa del rector ya descargado (sin descarga)",
  inventario_secop1: "Inventario SECOP I (luego adquisición asistida o rector aportado)",
  manual: "Rector aportado por el operador → análisis",
};

const rejectionLabels: Record<string, string> = {
  no_es_un_pdf: "El archivo no es un PDF.",
  pdf_incompleto: "El PDF está incompleto (falta el marcador final); descárguelo de nuevo.",
  supera_el_tamano_maximo: "El PDF supera el tamaño máximo admitido.",
  sin_rector_inventariado:
    "El proceso aún no tiene un documento rector inventariado; primero debe inventariarse.",
  corrida_activa: "Hay otra ejecución en curso; espere a que termine.",
  proceso_no_encontrado: "Proceso no encontrado en el panel.",
};

const pauseLabels: Record<string, string> = {
  inventario_secop1_detenido_por_sesion_o_presupuesto:
    "El inventario SECOP I se detuvo por la sesión o el presupuesto.",
};

const flowStatus: Record<FlowRecord["status"], [string, BadgeTone]> = {
  ejecutando: ["Ejecutando", "info"],
  pausada: ["Pausado: requiere su intervención", "review"],
  finalizada: ["Autorización completada", "good"],
  detenida: ["Detenido por un fallo", "critical"],
  cancelada: ["Cancelado: análisis interrumpido", "review"],
  detenida_por_solicitud: ["Detenido por su solicitud tras completar el lote", "good"],
};

const when = (value?: string | null) => (value ? formatBogotaNumericDateTime(value) : "—");

function Attach({ item, onDone }: { item: FlowItem; onDone: () => void }) {
  const attach = useMutation({
    mutationFn: (file: File) => nacionalApi.documentsAttach(item.key, file),
    onSuccess: (result) => {
      if (result.started) onDone();
    },
  });
  const reason =
    attach.data && !attach.data.started
      ? attach.data.reason
      : attach.error instanceof ApiError
        ? attach.error.message
        : null;
  return (
    <div className="small">
      <label>
        Aportar el PDF del rector (usted lo descarga del expediente; se valida y se analiza al
        instante):{" "}
        <input
          type="file"
          accept="application/pdf,.pdf"
          aria-label={`Aportar rector de ${item.key}`}
          disabled={attach.isPending}
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) attach.mutate(file);
          }}
        />
      </label>
      {attach.isPending && <span role="status"> Registrando…</span>}
      {reason && <span role="alert"> {rejectionLabels[reason] ?? reason}</span>}
    </div>
  );
}

function ItemRow({
  item,
  onAttached,
  selection,
}: {
  item: FlowItem;
  onAttached?: () => void;
  selection?: { checked: boolean; onToggle: () => void };
}) {
  return (
    <li>
      {selection && (
        <>
          <input
            type="checkbox"
            checked={selection.checked}
            onChange={selection.onToggle}
            aria-label={`Seleccionar ${item.key} para análisis urgente`}
          />{" "}
        </>
      )}
      {item.closing_soon && (
        <>
          <Badge tone="critical">Cierra en menos de 6 h</Badge>{" "}
        </>
      )}
      <strong>{item.key}</strong> · {item.entity_name} · {item.department ?? "—"} ·{" "}
      {item.amount_cop ? money(item.amount_cop) : "Cuantía por verificar"} · cierre{" "}
      {when(item.deadline_at)}
      {item.url && (
        <>
          {" "}
          ·{" "}
          <a href={item.url} target="_blank" rel="noreferrer">
            expediente
          </a>
        </>
      )}
      <div className="small">
        {item.object}
        {item.batch ? ` · lote ${item.batch}` : ""}
        {item.commercial_priority ? ` · prioridad ${item.commercial_priority}` : ""}
        {item.previously_deferred ? " · diferido antes" : ""}
        {item.stage ? ` · ${stageLabels[item.stage]}` : ""}
        {item.reason ? ` · ${reasonLabels[item.reason] ?? item.reason}` : ""}
      </div>
      {item.attachable && onAttached && <Attach item={item} onDone={onAttached} />}
    </li>
  );
}

function Unresolved({ flow }: { flow: FlowRecord }) {
  const unresolved = flow.unresolved;
  if (!unresolved || flow.status === "ejecutando") return null;
  if (!unresolved.count) {
    return (
      <p className="small">Todos los procesos de la autorización tienen lectura documental.</p>
    );
  }
  return (
    <div className="notice" role="note" aria-label="Pendientes de la autorización">
      <div>
        <strong>
          {unresolved.count} proceso(s) de esta autorización siguen sin lectura documental
        </strong>
        , con su motivo:
        <ul className="small">
          {Object.entries(unresolved.by_reason).map(([reason, count]) => (
            <li key={reason}>
              {reasonLabels[reason] ?? reason}: {count}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function FlowResult({ flow, active }: { flow: FlowRecord; active: boolean }) {
  const [label, tone] = flowStatus[flow.status];
  const client = useQueryClient();
  const cancel = useMutation({
    mutationFn: (afterBatch: boolean) => nacionalApi.documentsCancel(afterBatch),
    onSettled: () => void client.invalidateQueries({ queryKey: ["nacional-documents"] }),
  });
  const total = flow.plan.batches ?? 0;
  return (
    <div className="card" aria-label="Análisis documental">
      <p>
        <Badge tone={tone}>{label}</Badge> Análisis documental iniciado {when(flow.started_at)}
        {flow.finished_at ? ` · terminó ${when(flow.finished_at)}` : ""}
      </p>
      {active && (
        <p className="small" role="status">
          {flow.current_batch && total
            ? `Lote técnico ${flow.current_batch} de ${total}. `
            : "Preparando. "}
          El avance queda guardado después de cada paso.{" "}
          {flow.cancel_requested_at ? (
            "Cancelación solicitada: se detiene al terminar el paso actual."
          ) : (
            <>
              {flow.stop_after_batch_requested_at ? (
                "Se detendrá al terminar el lote técnico actual. "
              ) : (
                <button
                  className="btn sm"
                  disabled={cancel.isPending}
                  onClick={() => cancel.mutate(true)}
                >
                  Detener al terminar el lote
                </button>
              )}{" "}
              <button
                className="btn sm"
                disabled={cancel.isPending}
                onClick={() => cancel.mutate(false)}
              >
                Cancelar análisis
              </button>
            </>
          )}
        </p>
      )}
      <ol className="small">
        {flow.steps.map((step, i) => (
          <li key={`${step.name}-${i}`}>
            {step.status === "ok" ? "✔" : step.status === "fallido" ? "✖" : "…"} {step.label}
            {step.error ? ` (${step.error})` : ""}
            {step.exit_code && step.exit_code !== 0 ? ` (código ${step.exit_code})` : ""}
          </li>
        ))}
      </ol>
      {flow.status === "detenida_por_solicitud" && (
        <p role="status" className="small">
          Detenido por su solicitud tras completar{" "}
          {(flow.completed_batches?.length ?? 0) > 1 ? "los lotes" : "el lote"}{" "}
          {(flow.completed_batches ?? []).join(", ")}, sin fallos. Lo pendiente no se inició; al
          volver a confirmar se continúa sin repetir inventarios, descargas ni lecturas.
        </p>
      )}
      {flow.status === "cancelada" && (
        <p role="alert" className="notice">
          Análisis cancelado antes de completar el lote en curso. Lo ya hecho quedó guardado; al
          volver a confirmar se continúa con lo pendiente, sin repetir inventarios ni descargas.
        </p>
      )}
      {flow.manual_rejection && (
        <p role="alert" className="notice">
          El documento aportado no se registró ({flow.manual_rejection}). No se analizó nada.
        </p>
      )}
      {!!flow.secop1_skipped?.length && (
        <p className="small">
          Lotes SECOP I no admitidos por la cola de su corrida (quedan pendientes):{" "}
          {flow.secop1_skipped.map((s) => s.constancias.join(", ")).join(" · ")}
        </p>
      )}
      {flow.status === "pausada" && (
        <p role="alert" className="notice">
          Ejecución pausada de forma segura
          {flow.pause_reason
            ? `: ${
                pauseLabels[flow.pause_reason] ??
                (flow.pause_reason.startsWith("sesion_requiere_intervencion")
                  ? "la sesión de Licitaciones.info requiere su intervención (Edge dedicado, perfil único y listado de Contratos en la página 2)."
                  : flow.pause_reason)
              }`
            : "."}{" "}
          Lo ya hecho quedó guardado; al volver a confirmar se continúa con lo pendiente, sin
          repetir inventarios ni descargas.
        </p>
      )}
      {!!flow.batch_results?.length && (
        <p className="small">
          Lotes completados: {flow.batch_results.map((b) => b.batch).join(", ")}
        </p>
      )}
      {flow.status === "detenida" && (
        <p role="alert" className="notice">
          El flujo se detuvo en «
          {flow.steps.find((s) => s.status === "fallido")?.label ?? flow.error ?? "un paso"}». El
          resultado parcial quedó guardado; no se reintenta automáticamente.
        </p>
      )}
      <Unresolved flow={flow} />
      {!!flow.outcomes?.length && (
        <ul className="small" aria-label="Resultado por proceso">
          {flow.outcomes.map((o) => (
            <li key={o.key}>
              {o.key}:{" "}
              {o.pending_reason
                ? (pendingLabels[o.pending_reason] ?? o.pending_reason)
                : "con análisis"}
              {o.group ? ` · ${o.group}` : ""}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Authorized({ plan }: { plan: FlowPlan }) {
  const a = plan.authorized;
  if (!a) return null;
  return (
    <div className="notice info" role="note" aria-label="Operaciones autorizadas">
      <div>
        <strong>Esta confirmación autoriza exactamente este conjunto, y nada más:</strong>
        <ul className="small">
          {a.secop2_processes > 0 && (
            <li>
              {a.secop2_processes} procesos SECOP II, procesados en {a.secop2_batches} lote(s)
              técnico(s) de hasta {plan.limits.processes}
              {a.secop2_inventory_processes
                ? `: inventario de ${a.secop2_inventory_processes} (hasta ${a.secop2_inventory_credits_max} unidades internas${
                    a.secop2_inventory_credits_expected
                      ? `, habitual ≈ ${a.secop2_inventory_credits_expected}`
                      : ""
                  })`
                : ""}
              , hasta {a.secop2_document_downloads_max} descargas de documento rector
              {a.secop2_rereadings ? ` y ${a.secop2_rereadings} nuevas lecturas sin descarga` : ""},
              con lectura local completa.
            </li>
          )}
          {a.secop1_inventory_processes > 0 && (
            <li>
              Inventario de {a.secop1_inventory_processes} procesos SECOP I en{" "}
              {a.secop1_inventory_lots} lote(s) de hasta {plan.limits.secop1_lot} (una unidad por
              proceso). Sin descargas SECOP I: luego la adquisición es asistida o usted aporta el
              rector.
            </li>
          )}
          <li>
            Las unidades internas solo controlan el trabajo del programa; no son créditos de
            Licitaciones.info.
          </li>
          <li>
            Sin reintentos. Puede cancelar en cualquier momento; si la sesión requiere su
            intervención, se pausa. Lo hecho no se repite al continuar.
          </li>
        </ul>
      </div>
    </div>
  );
}

/**
 * Análisis documental: muestra el conjunto finito, comprueba la sesión cuando hace falta
 * inventario, pide una confirmación y sigue el progreso por lotes técnicos. Nunca reintenta.
 */
export function NacionalDocuments() {
  const client = useQueryClient();
  const [dialog, setDialog] = useState(false);
  const [scope, setScope] = useState<FlowScope>("run");
  const [picked, setPicked] = useState<string[]>([]);
  const [maxBatches, setMaxBatches] = useState(2);
  const confirming = useRef(false);
  const status = useQuery({
    queryKey: ["nacional-documents"],
    queryFn: nacionalApi.documentsStatus,
    retry: false,
    refetchInterval: (query) => (query.state.data?.active ? 2000 : false),
  });
  const readiness = useMutation({
    mutationFn: ({
      scope,
      selected,
      batches,
    }: {
      scope: FlowScope;
      selected?: string[];
      batches?: number;
    }) => nacionalApi.documentsReadiness(scope, selected, batches),
  });
  const start = useMutation({
    mutationFn: nacionalApi.documentsStart,
    onSettled: () => {
      setDialog(false);
      readiness.reset();
      void client.invalidateQueries({ queryKey: ["nacional-documents"] });
    },
  });
  const flow = status.data?.flow ?? null;
  const active = !!status.data?.active;
  const run = useQuery({
    queryKey: ["nacional-run"],
    queryFn: nacionalApi.runStatus,
    retry: false,
  });
  const lastRun = run.data?.run;
  // «Buscar y analizar»: al terminar la búsqueda se presenta de inmediato el análisis de la
  // corrida para autorizarlo; nunca se inicia sin la confirmación del operador.
  const previous = useRef<string | null>(null);
  const flowState = flow ? `${flow.flow_id}:${flow.status}` : null;
  useEffect(() => {
    if (previous.current?.endsWith(":ejecutando") && flowState !== previous.current) {
      void client.invalidateQueries({ queryKey: ["nacional"] });
      void client.invalidateQueries({ queryKey: ["nacional-run"] });
    }
    previous.current = flowState;
  }, [client, flowState]);

  const open = (chosen: FlowScope, selected?: string[], batches?: number) => {
    if (readiness.isPending || active) return;
    setScope(chosen);
    if (chosen !== "urgent") setPicked([]);
    setDialog(true);
    start.reset();
    readiness.mutate({ scope: chosen, selected, batches });
  };
  const toggle = (key: string) =>
    setPicked((keys) => (keys.includes(key) ? keys.filter((k) => k !== key) : [...keys, key]));
  const offer =
    !run.data?.active &&
    lastRun?.intent === "full" &&
    lastRun.status === "finalizada" &&
    !!lastRun.new_eligible?.length &&
    !active &&
    !dialog;
  const attached = () => {
    setDialog(false);
    readiness.reset();
    void client.invalidateQueries({ queryKey: ["nacional-documents"] });
  };

  if (status.isError) return null;
  const plan = readiness.data?.plan;
  const confirm = () => {
    const id = readiness.data?.confirmation_id;
    if (!id || confirming.current || start.isPending) return;
    confirming.current = true;
    start.mutate(id, { onSettled: () => (confirming.current = false) });
  };
  const analysedRun = flow?.plan.scope === "run" && flow.started_at > (lastRun?.started_at ?? "");
  return (
    <div>
      {offer && !analysedRun && (
        <div className="notice" role="alert" aria-label="Análisis documental pendiente">
          <div>
            <strong>
              La búsqueda terminó: {lastRun.new_eligible?.length} procesos nuevos aún no tienen
              análisis documental.
            </strong>{" "}
            Revise el conjunto y las operaciones externas, y autorice el análisis.{" "}
            <button className="btn sm primary" onClick={() => open("run")}>
              Revisar y autorizar el análisis
            </button>
          </div>
        </div>
      )}
      <button
        className="btn primary"
        disabled={active || readiness.isPending || start.isPending || dialog}
        onClick={() => open("run")}
      >
        {active ? "Análisis documental en curso…" : "Analizar documentos de esta corrida"}
      </button>{" "}
      <button
        className="btn"
        disabled={active || readiness.isPending || start.isPending || dialog}
        onClick={() => open("pending")}
      >
        Analizar documentos pendientes
      </button>
      {dialog && (
        <div className="card" role="dialog" aria-modal="true" aria-label="Análisis documental">
          {readiness.isPending && <p role="status">Preparando el plan (sin conexión)…</p>}
          {readiness.isError && (
            <p role="alert">No fue posible preparar el plan. No se ejecutó nada.</p>
          )}
          {readiness.data?.busy && (
            <p role="alert">Hay una búsqueda o un análisis en curso; espere a que termine.</p>
          )}
          {plan && !readiness.data?.busy && (
            <>
              <h2>
                {scope === "run"
                  ? "Analizar documentos de esta corrida"
                  : scope === "urgent"
                    ? "Analizar urgentes seleccionados"
                    : scope === "secop2_lotes"
                      ? `Solo SECOP II: hasta ${plan.authorization?.max_batches ?? 1} lote(s)`
                      : "Analizar documentos pendientes"}
              </h2>
              <p aria-label="Resumen de pendientes">
                {plan.counts.pending_eligible} elegibles sin lectura documental
                {plan.counts.by_source
                  ? ` (${plan.counts.by_source.secop2 ?? 0} SECOP II, ${plan.counts.by_source.secop1 ?? 0} SECOP I)`
                  : ""}{" "}
                · {plan.items.length} SECOP II avanzan automáticamente ·{" "}
                {plan.counts.secop1_inventory ?? 0} SECOP I a inventariar · {plan.counts.manual}{" "}
                requieren intervención humana
                {plan.counts.deferred
                  ? ` · ${plan.counts.deferred} fuera del máximo de seguridad`
                  : ""}
              </p>
              {scope === "pending" && !!plan.items.length && (
                <div className="notice" aria-label="Preparar autorización acotada">
                  <div>
                    <label>
                      Autorizar solo los primeros{" "}
                      <input
                        type="number"
                        min={1}
                        max={Math.min(plan.batches ?? 1, 6)}
                        value={maxBatches}
                        onChange={(e) =>
                          setMaxBatches(
                            Math.max(
                              1,
                              Math.min(Number(e.target.value) || 1, plan.batches ?? 1, 6),
                            ),
                          )
                        }
                        aria-label="Número máximo de lotes SECOP II"
                        style={{ width: "4em" }}
                      />{" "}
                      lote(s) SECOP II
                    </label>{" "}
                    <button
                      className="btn sm"
                      disabled={readiness.isPending}
                      onClick={() =>
                        open(
                          "secop2_lotes",
                          plan.items.filter((i) => (i.batch ?? 1) <= maxBatches).map((i) => i.key),
                          maxBatches,
                        )
                      }
                    >
                      Preparar autorización acotada
                    </button>
                    <div className="small">
                      Sin SECOP I, sin urgentes y sin procesos fuera de la lista; se detiene sola al
                      completar el último lote autorizado.
                    </div>
                  </div>
                </div>
              )}
              {scope === "secop2_lotes" && plan.authorization && (
                <div className="notice" role="status" aria-label="Autorización acotada">
                  <div>
                    <strong>
                      Fuente autorizada: SECOP II · máximo {plan.authorization.max_batches} lote(s)
                      técnico(s) · {plan.items.length} proceso(s) listados abajo.
                    </strong>{" "}
                    Ningún inventario ni descarga SECOP I. La ejecución se detiene sola al completar
                    el lote {plan.batches ?? plan.authorization.max_batches}; ningún proceso fuera
                    de esta lista se incorpora.
                    {!!plan.authorization.omitted.length && (
                      <ul aria-label="Omitidos de la autorización">
                        {plan.authorization.omitted.map((o) => (
                          <li key={o.key}>
                            {o.key} · {reasonLabels[o.reason] ?? o.reason}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              )}
              {!!plan.urgent?.length && scope !== "urgent" && scope !== "secop2_lotes" && (
                <div className="notice" role="alert" aria-label="Urgentes sin resolver">
                  <div>
                    <strong>
                      {plan.urgent.length} proceso(s) cierran en menos de 6 horas y aún no tienen
                      lectura documental.
                    </strong>{" "}
                    No ocupan los lotes automáticos, que empiezan por los cierres con margen para
                    ofertar. Si todavía puede presentar oferta, selecciónelos y analícelos aparte;
                    si no, revise el expediente.
                    <ul>
                      {plan.urgent.map((item) => (
                        <ItemRow
                          key={item.key}
                          item={item}
                          selection={
                            item.reason === "seleccion_manual_urgente"
                              ? {
                                  checked: picked.includes(item.key),
                                  onToggle: () => toggle(item.key),
                                }
                              : undefined
                          }
                        />
                      ))}
                    </ul>
                    {!!plan.urgent_selectable?.length && (
                      <button
                        className="btn sm"
                        disabled={!picked.length || readiness.isPending}
                        onClick={() => open("urgent", picked)}
                      >
                        Analizar urgentes seleccionados ({picked.length})
                      </button>
                    )}
                  </div>
                </div>
              )}
              {scope === "urgent" && (
                <p role="status" aria-label="Análisis urgente">
                  Solo los procesos seleccionados que cierran en menos de 6 horas; el plan general
                  no cambia.
                </p>
              )}
              <Authorized plan={plan} />
              {!!plan.secop1_lots?.length && (
                <details open>
                  <summary>
                    Inventario SECOP I (
                    {plan.secop1_lots.reduce((n, l) => n + l.constancias.length, 0)} procesos en{" "}
                    {plan.secop1_lots.length} lote(s))
                  </summary>
                  <ul>
                    {plan.secop1_lots.flatMap((lot) =>
                      lot.items.map((item) => <ItemRow key={item.key} item={item} />),
                    )}
                  </ul>
                </details>
              )}
              {plan.items.length === 0 ? (
                <p>No hay procesos SECOP II que puedan avanzar automáticamente ahora.</p>
              ) : (
                <>
                  <details open={plan.items.length <= 16}>
                    <summary>
                      SECOP II: {plan.items.length} procesos en {plan.batches ?? 1} lote(s)
                      técnico(s)
                    </summary>
                    <ul>
                      {plan.items.map((item) => (
                        <ItemRow key={item.key} item={item} />
                      ))}
                    </ul>
                  </details>
                </>
              )}
              {!!plan.deferred.length && (
                <details>
                  <summary>
                    Fuera del máximo de seguridad de una autorización ({plan.deferred.length}):
                    siguen pendientes para la siguiente
                  </summary>
                  <ul>
                    {plan.deferred.map((item) => (
                      <ItemRow key={item.key} item={item} />
                    ))}
                  </ul>
                </details>
              )}
              {!!plan.manual.length && (
                <details>
                  <summary>Requieren intervención humana ({plan.manual.length})</summary>
                  <p className="small">
                    Cada uno indica por qué. Cuando el rector es inaccesible, pesado o de SECOP I,
                    puede aportar el PDF: se valida y se analiza al instante, sin conexión.
                  </p>
                  <ul>
                    {plan.manual.map((item) => (
                      <ItemRow key={item.key} item={item} onAttached={attached} />
                    ))}
                  </ul>
                </details>
              )}
              {!!plan.counts.excluded && (
                <details>
                  <summary>Excluidos ({plan.counts.excluded})</summary>
                  <ul className="small">
                    {Object.entries(plan.excluded_by_reason).map(([reason, count]) => (
                      <li key={reason}>
                        {reasonLabels[reason] ?? reason}: {count}
                      </li>
                    ))}
                  </ul>
                  <ul>
                    {plan.excluded.map((item) => (
                      <ItemRow key={item.key} item={item} />
                    ))}
                  </ul>
                </details>
              )}
              <p className="small">
                Protecciones: lotes técnicos de {plan.limits.processes} · rector ≤{" "}
                {plan.limits.document_max_mib} MiB y {plan.limits.document_seconds} s por descarga,
                un intento por documento · lectura: primero las secciones de experiencia y
                requisitos habilitantes ({plan.limits.ocr_pages_initial} páginas), luego se amplía
                de {plan.limits.ocr_extension_pages} en {plan.limits.ocr_extension_pages} hasta
                completar el rector o llegar a una conclusión (tope de seguridad{" "}
                {plan.limits.ocr_pages_per_document_max} páginas por documento) · se registran las
                páginas leídas, las faltantes y el motivo · sin reintentos.
              </p>
              {plan.needs_session && !!readiness.data?.checks.length && (
                <ul className="small" aria-label="Preparación del navegador">
                  {readiness.data.checks.map((c) => (
                    <li key={c.name}>
                      {c.ok ? "✔" : "✖"} {checkTitles[c.name] ?? c.name}
                      {!c.ok && c.instruction ? ` — ${c.instruction}` : ""}
                    </li>
                  ))}
                </ul>
              )}
              {plan.needs_session &&
                !readiness.data?.ready &&
                (!!plan.items.length || !!plan.secop1_lots?.length) && (
                  <p role="alert">
                    El inventario necesita la sesión lista (Edge dedicado, perfil único, listado de
                    Contratos en la página 2). No se consultó nada.
                  </p>
                )}
              {readiness.data?.ready && (!!plan.items.length || !!plan.secop1_lots?.length) && (
                <button className="btn primary" disabled={start.isPending} onClick={confirm}>
                  Confirmar análisis documental
                </button>
              )}{" "}
            </>
          )}
          <button
            className="btn"
            disabled={start.isPending}
            onClick={() => {
              setDialog(false);
              readiness.reset();
            }}
          >
            {readiness.data?.ready ? "Cancelar" : "Cerrar"}
          </button>
        </div>
      )}
      {start.isError && (
        <p role="alert">
          {start.error instanceof ApiError && start.error.status === 409
            ? "No se inició: hay otra ejecución en curso, la confirmación venció o el plan cambió."
            : "No se pudo iniciar el análisis documental."}{" "}
          No se reintenta automáticamente.
        </p>
      )}
      {flow && <FlowResult flow={flow} active={active} />}
    </div>
  );
}
