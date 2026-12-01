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
  cierre_inminente: "Cierra en menos de 6 h",
  secop1_requiere_adquisicion_asistida:
    "SECOP I: requiere adquisición asistida (inicio de sesión manual)",
  fuente_no_secop: "Fuente distinta de SECOP",
  fuera_del_alcance_comercial: "Fuera del alcance comercial",
  pendiente_antiguo_oculto: "Pendiente antiguo oculto por la limpieza (reversible)",
  lectura_parcial_sin_mas_documentos: "Lectura parcial sin documentos adicionales",
  analisis_pendiente_sin_plan: "Rector descargado, análisis pendiente",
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
  inventario_secop1: "Solo inventario SECOP I (la descarga del rector es asistida)",
};

const pauseLabels: Record<string, string> = {
  inventario_secop1_detenido_por_sesion_o_presupuesto:
    "El inventario SECOP I se detuvo por la sesión o el presupuesto.",
};

const flowStatus: Record<FlowRecord["status"], [string, BadgeTone]> = {
  ejecutando: ["Ejecutando", "info"],
  pausada: ["Pausado: requiere su intervención", "review"],
  finalizada: ["Finalizado", "good"],
  detenida: ["Detenido", "critical"],
};

const when = (value?: string | null) => (value ? formatBogotaNumericDateTime(value) : "—");

function ItemRow({ item }: { item: FlowItem }) {
  return (
    <li>
      <strong>{item.key}</strong> · {item.entity_name} · {item.department ?? "—"} ·{" "}
      {item.amount_cop ? money(item.amount_cop) : "Cuantía por verificar"} · cierre{" "}
      {when(item.deadline_at)}
      <div className="small">
        {item.object}
        {item.batch ? ` · lote ${item.batch}` : ""}
        {item.commercial_priority ? ` · prioridad ${item.commercial_priority}` : ""}
        {item.previously_deferred ? " · diferido antes" : ""}
        {item.stage ? ` · ${stageLabels[item.stage]}` : ""}
        {item.reason ? ` · ${reasonLabels[item.reason] ?? item.reason}` : ""}
      </div>
    </li>
  );
}

function FlowResult({ flow }: { flow: FlowRecord }) {
  const [label, tone] = flowStatus[flow.status];
  return (
    <div className="card" aria-label="Análisis documental">
      <p>
        <Badge tone={tone}>{label}</Badge> Análisis documental iniciado {when(flow.started_at)}
        {flow.finished_at ? ` · terminó ${when(flow.finished_at)}` : ""}
      </p>
      <ol className="small">
        {flow.steps.map((step, i) => (
          <li key={`${step.name}-${i}`}>
            {step.status === "ok" ? "✔" : step.status === "fallido" ? "✖" : "…"} {step.label}
            {step.error ? ` (${step.error})` : ""}
            {step.exit_code && step.exit_code !== 0 ? ` (código ${step.exit_code})` : ""}
          </li>
        ))}
      </ol>
      {flow.status === "finalizada" && (
        <p className="small">
          Lote terminado. Los procesos que quedaron diferidos siguen pendientes: puede revisar el
          siguiente lote con «Analizar documentos pendientes», sin repetir la búsqueda.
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

/**
 * «Analizar documentos pendientes»: muestra el plan, comprueba la sesión cuando
 * hace falta inventario, pide confirmación y sigue el progreso. Nunca reintenta.
 */
function Authorized({ plan }: { plan: FlowPlan }) {
  const a = plan.authorized;
  if (!a) return null;
  return (
    <div className="notice info" role="note" aria-label="Operaciones autorizadas">
      <div>
        <strong>Esta confirmación autoriza como máximo:</strong>
        <ul className="small">
          {a.secop2_processes > 0 && (
            <li>
              {a.secop2_processes} procesos SECOP II en {a.secop2_batches} lote(s) de hasta{" "}
              {plan.limits.processes}: inventario de hasta {a.secop2_inventory_credits_max} unidades
              internas
              {a.secop2_inventory_credits_expected
                ? ` (habitual ≈ ${a.secop2_inventory_credits_expected})`
                : ""}{" "}
              y hasta {a.secop2_document_downloads_max} descargas de documento rector, con análisis
              local.
            </li>
          )}
          {a.secop1_inventory_processes > 0 && (
            <li>
              Inventario de {a.secop1_inventory_processes} procesos SECOP I en{" "}
              {a.secop1_inventory_lots} lote(s) de hasta {plan.limits.secop1_lot} (hasta{" "}
              {a.secop1_inventory_credits_max} unidades). Sin descargas SECOP I: la adquisición del
              rector es asistida y se confirma aparte.
            </li>
          )}
          <li>Sin reintentos. Si la sesión requiere intervención, se pausa de forma segura.</li>
        </ul>
      </div>
    </div>
  );
}

export function NacionalDocuments() {
  const client = useQueryClient();
  const [dialog, setDialog] = useState(false);
  const [scope, setScope] = useState<FlowScope>("run");
  const confirming = useRef(false);
  const status = useQuery({
    queryKey: ["nacional-documents"],
    queryFn: nacionalApi.documentsStatus,
    retry: false,
    refetchInterval: (query) => (query.state.data?.active ? 2000 : false),
  });
  const readiness = useMutation({ mutationFn: nacionalApi.documentsReadiness });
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
  const previous = useRef<string | null>(null);
  const flowState = flow ? `${flow.flow_id}:${flow.status}` : null;
  useEffect(() => {
    if (previous.current?.endsWith(":ejecutando") && flowState !== previous.current) {
      void client.invalidateQueries({ queryKey: ["nacional"] });
      void client.invalidateQueries({ queryKey: ["nacional-run"] });
    }
    previous.current = flowState;
  }, [client, flowState]);

  if (status.isError) return null;
  const plan = readiness.data?.plan;
  const open = (chosen: FlowScope) => {
    if (readiness.isPending || active) return;
    setScope(chosen);
    setDialog(true);
    start.reset();
    readiness.mutate(chosen);
  };
  const confirm = () => {
    const id = readiness.data?.confirmation_id;
    if (!id || confirming.current || start.isPending) return;
    confirming.current = true;
    start.mutate(id, { onSettled: () => (confirming.current = false) });
  };
  return (
    <div>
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
                  : "Analizar documentos pendientes"}
              </h2>
              <p aria-label="Resumen de pendientes">
                {plan.counts.pending_eligible} pendientes elegibles · {plan.counts.next_batch} en el
                próximo lote (máximo {plan.limits.processes}) · {plan.counts.deferred} quedan para
                lotes siguientes · {plan.counts.manual} requieren intervención manual
              </p>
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
                  <p>
                    {plan.batches && plan.batches > 1
                      ? `SECOP II: ${plan.items.length} procesos en ${plan.batches} lotes`
                      : `Próximo lote (${plan.items.length})`}
                    :
                  </p>
                  <ul>
                    {plan.items.map((item) => (
                      <ItemRow key={item.key} item={item} />
                    ))}
                  </ul>
                </>
              )}
              {!!plan.deferred.length && (
                <details>
                  <summary>
                    Diferidos por límite del lote ({plan.deferred.length}): siguen pendientes para
                    el siguiente lote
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
                  <summary>Requieren intervención manual ({plan.manual.length})</summary>
                  <ul>
                    {plan.manual.map((item) => (
                      <ItemRow key={item.key} item={item} />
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
                Límites: hasta {plan.limits.processes} procesos · inventario ≤{" "}
                {plan.limits.inventory_credits} créditos internos y {plan.limits.inventory_seconds}{" "}
                s · rector ≤ {plan.limits.document_max_mib} MiB y {plan.limits.document_seconds} s
                por documento · OCR {plan.limits.ocr_pages_per_governing_document} páginas por
                rector más una ampliación de {plan.limits.ocr_extension_pages} · sin reintentos.
                SECOP II solamente; SECOP I queda pendiente de adquisición asistida.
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
      {flow && <FlowResult flow={flow} />}
    </div>
  );
}
