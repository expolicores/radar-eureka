import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge } from "../../components/Badge";
import { formatBogotaNumericDateTime } from "../../lib/format";
import { secop1Api, type Secop1Document, type Secop1Queue } from "./nacionalApi";

const when = (value?: string | null) => (value ? formatBogotaNumericDateTime(value) : "—");
const short = (hash: string) => `${hash.slice(0, 8)}…${hash.slice(-4)}`;

const outcomeLabels: Record<string, string> = {
  stored: "Rector adquirido",
  rejected: "Rechazado (límite de tamaño, tiempo o contenido)",
  uncertain: "Cierre incierto",
  error: "Error",
};

function DocumentList({ documents }: { documents: Secop1Document[] }) {
  return (
    <ul className="small">
      {documents.map((d) => (
        <li key={d.constancia}>
          <strong>{d.constancia}</strong> · {d.entity_name ?? "—"} · {d.document ?? "documento"}
          {d.displayed_size ? ` (${d.displayed_size})` : ""} · cierre {when(d.deadline_at)}
          {d.commercial_priority ? ` · prioridad ${d.commercial_priority}` : ""}
          {d.human_reviewed ? " · ya tiene revisión humana" : ""}
          {d.validity && d.validity !== "open" ? " · no vigente" : ""}
        </li>
      ))}
    </ul>
  );
}

/**
 * Adquisición asistida SECOP I: el inicio de sesión lo hace siempre el operador en la ventana
 * desechable del Edge dedicado; la interfaz solo reemplaza los archivos de bandera.
 */
export function NacionalSecop1() {
  const client = useQueryClient();
  const [preview, setPreview] = useState<{ queue: Secop1Queue; id: string } | null>(null);
  const status = useQuery({
    queryKey: ["nacional-secop1"],
    queryFn: secop1Api.status,
    retry: false,
    refetchInterval: (query) => (query.state.data?.active ? 1500 : false),
  });
  const refresh = () => void client.invalidateQueries({ queryKey: ["nacional-secop1"] });
  const readiness = useMutation({
    mutationFn: secop1Api.readiness,
    onSuccess: (data) =>
      setPreview(
        data.queue && data.confirmation_id ? { queue: data.queue, id: data.confirmation_id } : null,
      ),
  });
  const start = useMutation({
    mutationFn: secop1Api.start,
    onSettled: () => {
      setPreview(null);
      refresh();
    },
  });
  const ready = useMutation({ mutationFn: secop1Api.operatorReady, onSettled: refresh });
  const confirm = useMutation({ mutationFn: secop1Api.confirm, onSettled: refresh });
  const stop = useMutation({ mutationFn: secop1Api.stop, onSettled: refresh });
  const session = status.data?.session ?? null;
  const active = !!status.data?.active;
  const previous = useRef<string | null>(null);
  const state = session ? `${session.session_id}:${session.status}` : null;
  useEffect(() => {
    if (previous.current?.endsWith(":ejecutando") && state !== previous.current) {
      void client.invalidateQueries({ queryKey: ["nacional"] });
    }
    previous.current = state;
  }, [client, state]);

  if (status.isError || !status.data) return null;
  const queues = status.data.queues;
  if (!queues.length && !session) return null;
  return (
    <section className="card" aria-label="Adquisición asistida SECOP I">
      <h2>Adquisición asistida SECOP I</h2>
      <p className="small">
        Usted inicia sesión en la ventana desechable del Edge dedicado; Eureka no inicia sesión por
        usted. Máximo 5 documentos por lote, un envío por documento, sin reintentos; se detiene tras
        2 fallos seguidos. Al adquirir el rector se analiza localmente.
      </p>
      {!active && !preview && (
        <ul>
          {queues.map((q) => (
            <li key={q.run}>
              {q.documents.length} documento(s) · primer cierre{" "}
              {when(q.documents.map((d) => d.deadline_at ?? "9999").sort()[0])}{" "}
              <button
                className="btn sm"
                disabled={readiness.isPending}
                onClick={() => readiness.mutate(q.run)}
              >
                Preparar adquisición
              </button>
            </li>
          ))}
        </ul>
      )}
      {preview && !active && (
        <div role="dialog" aria-label="Preparar adquisición SECOP I">
          <p>
            Lote <code>{short(preview.queue.batch_sha256)}</code> · {preview.queue.documents.length}{" "}
            documento(s), un envío por documento, hasta {preview.queue.limits.max_mib} MiB y{" "}
            {preview.queue.limits.seconds_per_document} s cada uno:
          </p>
          <DocumentList documents={preview.queue.documents} />
          <button
            className="btn primary"
            disabled={start.isPending}
            onClick={() => start.mutate(preview.id)}
          >
            Abrir ventana de inicio de sesión
          </button>{" "}
          <button className="btn" onClick={() => setPreview(null)}>
            Cancelar
          </button>
        </div>
      )}
      {session && (
        <div aria-label="Estado de la adquisición">
          <p>
            <Badge
              tone={
                session.status === "finalizada"
                  ? "good"
                  : session.status === "detenida"
                    ? "critical"
                    : "info"
              }
            >
              {active ? (session.stage_label ?? "Iniciando") : session.status}
            </Badge>{" "}
            Lote <code>{short(session.batch_sha256)}</code> · iniciado {when(session.started_at)}
          </p>
          {active && session.stage === "awaiting_manual_login" && (
            <p role="alert">
              Se abrió una ventana nueva del Edge dedicado. Inicie sesión usted mismo con el perfil
              Vila Frontier y deje una sola pestaña en Contratos; luego pulse «Ya inicié sesión».{" "}
              <button className="btn sm primary" onClick={() => ready.mutate()}>
                Ya inicié sesión
              </button>
            </p>
          )}
          {active && session.stage === "awaiting_batch_confirmation" && (
            <div role="alert">
              <p>Comprobación pasiva superada. Confirme exactamente este lote:</p>
              <DocumentList documents={session.documents} />
              <button
                className="btn sm primary"
                disabled={confirm.isPending}
                onClick={() => confirm.mutate(session.batch_sha256)}
              >
                Confirmar lote {short(session.batch_sha256)}
              </button>
            </div>
          )}
          {active && (
            <button className="btn sm" onClick={() => stop.mutate()}>
              Detener
            </button>
          )}
          {!active && session.outcomes && (
            <ul className="small" aria-label="Resultado de la adquisición">
              {session.outcomes.map((o) => (
                <li key={o.constancia ?? o.outcome}>
                  {o.constancia}: {outcomeLabels[o.outcome] ?? o.outcome}
                  {o.reason ? ` (${o.reason})` : ""}
                </li>
              ))}
            </ul>
          )}
          {!active && session.analysis && (
            <p className="small">Análisis local del rector: {session.analysis}</p>
          )}
          {!active && session.reason && (
            <p className="small">Motivo del cierre: {session.reason}. No se reintenta.</p>
          )}
        </div>
      )}
    </section>
  );
}
