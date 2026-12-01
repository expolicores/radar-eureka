import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { ApiError } from "../../api/client";
import { Badge, type BadgeTone } from "../../components/Badge";
import { formatBogotaNumericDateTime } from "../../lib/format";
import { nacionalApi, type RunReadiness, type RunRecord } from "./nacionalApi";

const checkTitles: Record<string, string> = {
  edge: "Edge dedicado abierto (puerto 9232)",
  tabs: "Una sola pestaña, en Contratos",
  marker: "Sin marcador preventivo",
  preflight: "Sesión válida y perfil único configurado",
  session: "Consulta del listado aceptada hace menos de 15 minutos",
};

const statusText: Record<RunRecord["status"], [string, BadgeTone]> = {
  preparando: ["Preparación", "neutral"],
  ejecutando: ["Ejecutando", "info"],
  finalizada: ["Finalizada", "good"],
  detenida: ["Detenida", "critical"],
};

const errorText: Record<string, string> = {
  session_not_ready:
    "La sesión no estaba lista al iniciar (sin consulta reciente del listado). No se gastaron créditos de búsqueda.",
  session_expired: "La sesión de Licitaciones.info venció durante la corrida.",
  profile_mismatch: "El perfil seleccionado no es el configurado.",
  interrupted: "La corrida fue interrumpida.",
};

const stopText: Record<string, string> = {
  window_start_reached: "se alcanzó el inicio de la ventana",
  provider_end: "el proveedor no tiene más avisos",
  page_budget: "se agotó el límite de páginas",
  provider_repeated_page: "el proveedor repitió una página",
};

const when = (value?: string | null) => (value ? formatBogotaNumericDateTime(value) : "—");

function Checklist({ readiness }: { readiness: RunReadiness }) {
  return (
    <ul className="small" aria-label="Preparación del navegador">
      {readiness.checks.map((check) => (
        <li key={check.name}>
          {check.ok ? "✔" : "✖"} {checkTitles[check.name] ?? check.name}
          {!check.ok && check.instruction && (
            <div>
              <strong>Qué hacer:</strong> {check.instruction}
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

function RunResult({ run }: { run: RunRecord }) {
  const [label, tone] = statusText[run.status] ?? [run.status, "neutral"];
  const terminal = run.status === "finalizada" || run.status === "detenida";
  const coverage = run.coverage;
  return (
    <div className="card" aria-label="Corrida nacional">
      <p>
        <Badge tone={tone}>{label}</Badge> Corrida iniciada {when(run.started_at)}
        {run.finished_at ? ` · terminó ${when(run.finished_at)}` : ""}
      </p>
      <p className="small" role="status">
        Páginas procesadas: {run.pages.length} · avisos recibidos: {run.notices_received} ·
        créditos: {run.credits_used ?? (terminal ? "no informados" : "se informan al final")}
      </p>
      {run.status === "finalizada" && (
        <>
          <p>
            {run.notices_discovered ?? 0} procesos únicos · {run.new_identities ?? 0} nuevos ·{" "}
            {run.duplicates_known ?? 0} ya conocidos · {run.new_eligible?.length ?? 0} nuevos que
            superaron los filtros comerciales
          </p>
          {!!run.new_eligible?.length && (
            <p className="small">Nuevos relevantes: {run.new_eligible.join(", ")}</p>
          )}
          {!!run.new_eligible?.length && (
            <>
              <Link className="btn sm primary" to="/eureka/nacional?view=new">
                {run.new_eligible.length === 1
                  ? "Ver el nuevo"
                  : `Ver los ${run.new_eligible.length} nuevos`}
              </Link>{" "}
            </>
          )}
          <Link className="btn sm" to="/eureka/nacional">
            Abrir «Requieren atención»
          </Link>
        </>
      )}
      {terminal && coverage && (
        <p className="small">
          Periodo observado: {when(coverage.oldest_published_seen)} a{" "}
          {when(coverage.newest_published_seen)} · ventana solicitada desde{" "}
          {when(coverage.window_start)}
          {run.stop_reason
            ? ` · se detuvo porque ${stopText[run.stop_reason] ?? run.stop_reason}`
            : ""}
        </p>
      )}
      {terminal && run.freshness && run.freshness.level !== "sin_datos" && (
        <p
          className={run.freshness.level === "al_dia" ? "small" : "notice"}
          role={run.freshness.level === "advertencia" ? "alert" : "note"}
          aria-label="Frescura del feed"
        >
          <strong>
            {run.freshness.level === "advertencia"
              ? "Atraso anormal del feed. "
              : run.freshness.level === "informativo"
                ? "Búsqueda fuera del horario hábil. "
                : "Feed al día. "}
          </strong>
          {run.freshness.message}
        </p>
      )}
      {terminal &&
        (run.window_covered ? (
          <p className="small">La paginación alcanzó el inicio de la ventana de 3 días.</p>
        ) : (
          <p className="notice" role="note">
            La paginación no alcanzó el inicio de la ventana de 3 días: la ventana no quedó cubierta
            completa.
          </p>
        ))}
      {run.status === "detenida" && (
        <div role="alert" className="notice">
          <div>
            <strong>La corrida se detuvo.</strong>{" "}
            {run.stopped_by === "tiempo_maximo" && "Se alcanzó el tiempo máximo. "}
            {run.error && `Error al ejecutar el motor (${run.error}). `}
            {run.error_codes?.map((code) => errorText[code] ?? code).join(" ")}
            {run.runner_status && ` Estado del motor: ${run.runner_status}.`} El resultado quedó
            guardado; no se reintenta automáticamente.
          </div>
        </div>
      )}
    </div>
  );
}

export function NacionalRun() {
  const client = useQueryClient();
  const [dialog, setDialog] = useState(false);
  const confirming = useRef(false);
  const status = useQuery({
    queryKey: ["nacional-run"],
    queryFn: nacionalApi.runStatus,
    retry: false,
    refetchInterval: (query) => (query.state.data?.active ? 2000 : false),
  });
  const readiness = useMutation({ mutationFn: nacionalApi.runReadiness });
  const start = useMutation({
    mutationFn: nacionalApi.runStart,
    onSettled: () => {
      setDialog(false);
      readiness.reset();
      void client.invalidateQueries({ queryKey: ["nacional-run"] });
    },
  });
  const run = status.data?.run ?? null;
  const active = !!status.data?.active;
  // Al terminar una corrida observada en esta página, recargar contadores y listado.
  const previous = useRef<string | null>(null);
  const runState = run ? `${run.run_id}:${run.status}` : null;
  useEffect(() => {
    const wasRunning = !!previous.current && /:(preparando|ejecutando)$/.test(previous.current);
    if (wasRunning && run?.panel_refreshed && runState !== previous.current) {
      void client.invalidateQueries({ queryKey: ["nacional"] });
    }
    previous.current = runState;
  }, [client, run?.panel_refreshed, runState]);

  const open = () => {
    if (readiness.isPending || active) return;
    setDialog(true);
    start.reset();
    readiness.mutate();
  };
  const cancel = () => {
    setDialog(false);
    readiness.reset();
  };
  const confirm = () => {
    const id = readiness.data?.confirmation_id;
    if (!id || confirming.current || start.isPending) return;
    confirming.current = true;
    start.mutate(id, { onSettled: () => (confirming.current = false) });
  };
  const config = readiness.data?.configuration;

  if (status.isError) return null;
  return (
    <div>
      <button
        className="btn primary"
        disabled={active || readiness.isPending || start.isPending || dialog}
        onClick={open}
      >
        {active ? "Búsqueda nacional en curso…" : "Ejecutar búsqueda nacional"}
      </button>
      {dialog && (
        <div className="card" role="dialog" aria-modal="true" aria-label="Búsqueda nacional">
          {readiness.isPending && (
            <p role="status">Comprobando el navegador (sin gastar créditos)…</p>
          )}
          {readiness.isError && (
            <p role="alert">
              No fue posible comprobar el navegador. No se ejecutó ninguna búsqueda.
            </p>
          )}
          {readiness.data?.busy && <p role="alert">Ya hay una búsqueda nacional en curso.</p>}
          {readiness.data && !readiness.data.busy && !readiness.data.ready && (
            <>
              <h2>El navegador no está listo</h2>
              <p className="small">
                No se ejecutó ninguna búsqueda ni se gastaron créditos. Abra el Edge dedicado,
                inicie sesión manualmente y pase el listado de Contratos a la página 2; luego vuelva
                a comprobar.
              </p>
              <Checklist readiness={readiness.data} />
              <button className="btn sm" onClick={() => readiness.mutate()}>
                Volver a comprobar
              </button>
            </>
          )}
          {readiness.data?.ready && config && (
            <>
              <h2>Confirmar búsqueda nacional</h2>
              <Checklist readiness={readiness.data} />
              <ul>
                <li>
                  Alcance: toda Colombia · {config.sources.join(" y ")} · perfil comercial vigente
                </li>
                <li>Ventana: últimos {config.recent_days} días desde el inicio de la corrida</li>
                <li>
                  Límites: hasta {config.discovery_pages} páginas, {config.request_credits} créditos
                  y {config.duration_seconds} segundos
                </li>
                <li>
                  Solo descubrimiento: sin inventarios, descargas, streaming ni envíos documentales
                </li>
              </ul>
              <p className="small">
                Esta confirmación autoriza una sola corrida; no se repite ni se programa.
              </p>
              <button className="btn primary" disabled={start.isPending} onClick={confirm}>
                Confirmar ejecución
              </button>{" "}
            </>
          )}
          <button className="btn" disabled={start.isPending} onClick={cancel}>
            {readiness.data?.ready ? "Cancelar" : "Cerrar"}
          </button>
        </div>
      )}
      {start.isError && (
        <p role="alert">
          {start.error instanceof ApiError && start.error.status === 409
            ? "No se inició la corrida: ya hay una en curso o la confirmación venció. Vuelva a comprobar antes de confirmar."
            : "No se pudo iniciar la corrida."}{" "}
          No se reintenta automáticamente.
        </p>
      )}
      {run && <RunResult run={run} />}
    </div>
  );
}
