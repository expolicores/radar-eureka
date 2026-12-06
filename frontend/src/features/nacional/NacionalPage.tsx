import { Fragment, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router";
import { Badge, type BadgeTone } from "../../components/Badge";
import { Pagination } from "../../components/Pagination";
import { formatBogotaNumericDateTime } from "../../lib/format";
import { money } from "../eureka/types";
import {
  nacionalApi,
  type ProcessDetail,
  type ProcessSummary,
  type ReviewInput,
} from "./nacionalApi";
import { NacionalDocuments } from "./NacionalDocuments";
import { LabelEditor } from "./NacionalLabel";
import { budgetLabels, exclusionLabels, pendingLabels } from "./nacionalLabels";
import { NacionalRun } from "./NacionalRun";
import { NacionalSecop1 } from "./NacionalSecop1";

/** Grupos visibles: la revisión humana va primero y nunca cambia el estado formal. */
const groupLabels: Record<string, string> = {
  human_favorable: "Favorable — confirmado por revisión humana",
  confirmed: "Experiencia no exigida (confirmado)",
  priority_review: "Prioritario para revisión humana",
  uncertain: "Hallazgo con incertidumbre",
  human_undetermined: "Incertidumbre confirmada por revisión humana",
  not_analyzed: "Pendiente de análisis documental",
  experience_indications: "Indicios de experiencia exigida",
  experience_required: "Experiencia exigida",
  human_requirement: "Experiencia exigida — confirmada por revisión humana",
};
const groupTones: Record<string, BadgeTone> = {
  human_favorable: "good",
  confirmed: "good",
  priority_review: "info",
  uncertain: "review",
  human_undetermined: "review",
  not_analyzed: "neutral",
  experience_indications: "serious",
  experience_required: "critical",
  human_requirement: "critical",
};
const views: Record<string, string> = {
  new: "Nuevos de la última corrida",
  attention: "Requieren atención",
  open: "Abiertos",
  validity_review: "Vigencia por confirmar",
  history: "Histórico",
  excluded: "Descartes",
};
const formalLabels: Record<string, string> = {
  no_experience_required: "No exige experiencia",
  experience_required: "Exige experiencia",
  experience_ambiguous: "Ambiguo",
  not_resolved: "No resuelto",
};
const documentLabels: Record<string, string> = {
  sin_inventario: "Sin inventario",
  inventario_incompleto: "Inventario incompleto",
  rector_pendiente: "Rector pendiente",
  sin_rector_identificado: "Sin rector identificado",
  bloqueado_por_tamano: "Bloqueado por tamaño",
  analizado: "Analizado",
  analizado_parcial: "Lectura parcial",
};
const experienceLabels: Record<string, string> = {
  no_experience_requirement_found: "No exige experiencia",
  experience_requirement_found: "Exige experiencia",
  undetermined: "Sin determinar",
};
const commercialLabels: Record<string, string> = {
  interesting: "Interesante",
  not_interesting: "No interesante",
  pending: "Pendiente",
};
const sorts: Record<string, string> = {
  deadline: "Cierre más próximo",
  priority: "Hallazgo y cierre",
  amount_desc: "Presupuesto mayor",
  amount_asc: "Presupuesto menor",
  published_desc: "Publicación reciente",
};

const when = (value?: string | null) =>
  value
    ? formatBogotaNumericDateTime(/(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}-05:00`)
    : "Sin fecha";

function GroupBadge({
  group,
  urgent,
  isNew,
}: {
  group: string;
  urgent?: boolean;
  isNew?: boolean;
}) {
  // «Nuevo» = nuevo para Eureka en la última corrida; no es una etiqueta de experiencia.
  return (
    <>
      {isNew && <Badge tone="info">Nuevo</Badge>}
      <Badge tone={groupTones[group] ?? "neutral"}>{groupLabels[group] ?? group}</Badge>
      {urgent && <Badge tone="critical">Urgente</Badge>}
    </>
  );
}

function reviewEntry(row: ProcessSummary) {
  if (row.review_entered_at) return when(row.review_entered_at);
  if (row.review_entry_basis === "anterior_al_registro")
    return "No disponible (anterior al registro)";
  // Revisado a mano antes de que existiera el registro: la fecha no se puede reconstruir.
  if (row.human.reviewed) return "No disponible (revisado antes del registro)";
  return "Aún no";
}

function TraceDates({ row }: { row: ProcessSummary }) {
  return (
    <div className="small">
      <div>Descubierto el {row.first_seen_at ? when(row.first_seen_at) : "—"}</div>
      <div>Ingresó a revisión: {reviewEntry(row)}</div>
      <div>Última vez observado: {row.last_seen_at ? when(row.last_seen_at) : "—"}</div>
    </div>
  );
}

function humanText(row: ProcessSummary) {
  const parts = [
    row.human.experience ? experienceLabels[row.human.experience] : "",
    row.human.commercial ? commercialLabels[row.human.commercial] : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "Sin revisión";
}

function SecopLink({ url }: { url?: string | null }) {
  return url && /^https?:\/\//i.test(url) ? (
    <a href={url} target="_blank" rel="noopener noreferrer">
      Abrir expediente SECOP
    </a>
  ) : (
    <span className="small">Expediente no disponible</span>
  );
}

function ReviewForm({ process }: { process: ProcessDetail }) {
  const client = useQueryClient();
  const [form, setForm] = useState<ReviewInput>({ experience: "", commercial: "", note: "" });
  const [evidence, setEvidence] = useState("");
  const save = useMutation({
    mutationFn: () =>
      nacionalApi.review(process.key, {
        ...form,
        evidence: evidence ? [evidence] : [],
      }),
    onSuccess: () => {
      setForm({ experience: "", commercial: "", note: "" });
      setEvidence("");
      void client.invalidateQueries({ queryKey: ["nacional"] });
    },
  });
  return (
    <form
      className="card"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      <h2>Otra revisión humana (valoración comercial, fecha)</h2>
      <p className="small">
        Se agrega al registro nacional y conserva el historial. No cambia el estado formal del
        clasificador, los hallazgos ni el MPNE.
      </p>
      <div className="filters">
        <label>
          Conclusión sobre experiencia
          <select
            value={form.experience}
            onChange={(e) => setForm({ ...form, experience: e.target.value })}
          >
            <option value="">Sin cambio</option>
            <option value="no_requirement">No exige experiencia</option>
            <option value="requirement">Exige experiencia</option>
            <option value="undetermined">Sin determinar</option>
          </select>
        </label>
        <label>
          Valoración comercial
          <select
            value={form.commercial}
            onChange={(e) => setForm({ ...form, commercial: e.target.value })}
          >
            <option value="">Sin cambio</option>
            <option value="interesting">Interesante</option>
            <option value="not_interesting">No interesante</option>
            <option value="pending">Pendiente</option>
          </select>
        </label>
        <label>
          Fecha
          <input
            type="date"
            value={form.date ?? ""}
            onChange={(e) => setForm({ ...form, date: e.target.value })}
          />
        </label>
      </div>
      <label>
        Observación
        <textarea
          rows={3}
          maxLength={5000}
          value={form.note}
          onChange={(e) => setForm({ ...form, note: e.target.value })}
        />
      </label>
      <label>
        Evidencia (documento y página)
        <input value={evidence} onChange={(e) => setEvidence(e.target.value)} />
      </label>
      <label>
        <input
          type="checkbox"
          checked={!!form.supersede}
          onChange={(e) => setForm({ ...form, supersede: e.target.checked })}
        />{" "}
        Reemplazar una revisión anterior distinta (queda en el historial)
      </label>
      <button
        className="btn primary"
        disabled={save.isPending || (!form.experience && !form.commercial)}
      >
        Guardar revisión
      </button>
      {save.isSuccess && <p role="status">Revisión registrada</p>}
      {save.isError && <p role="alert">{save.error.message}</p>}
    </form>
  );
}

function Detail({ identity }: { identity: string }) {
  const query = useQuery({
    queryKey: ["nacional", "detail", identity],
    queryFn: () => nacionalApi.process(identity),
  });
  if (query.isPending) return <p role="status">Cargando proceso…</p>;
  if (query.isError)
    return (
      <p role="alert">
        No fue posible cargar el proceso. <Link to="/eureka/nacional">Volver</Link>
      </p>
    );
  const p = query.data;
  const a = p.analysis;
  const rectors = p.documents.filter((d) => d.role === "primary" || d.role_hint === "primary");
  const superseded = new Set(p.human_reviews.flatMap((r) => r.supersedes ?? []));
  return (
    <section>
      <Link to="/eureka/nacional">← UCa Nacional sin experiencia</Link>
      <h1>{p.key}</h1>
      <p>
        <GroupBadge group={p.group} urgent={p.urgent} isNew={p.new_in_latest_run} />{" "}
        {p.mpne_control && <Badge tone="info">Control MPNE</Badge>}
      </p>
      <p>
        {p.entity_name} · {[p.municipality, p.department].filter(Boolean).join(", ")}
      </p>
      <p style={{ whiteSpace: "pre-wrap" }}>{p.object}</p>
      <p>
        {money(p.amount)} · {p.modality ?? "Modalidad no informada"} · Cierre: {when(p.deadline_at)}{" "}
        (Bogotá) · {views[p.view] ?? p.view}
      </p>
      <SecopLink url={p.url} />
      <article className="card" aria-label="Trazabilidad">
        <h2>Trazabilidad (hora de Colombia)</h2>
        <TraceDates row={p} />
        <p className="small">
          {p.first_seen_basis === "fecha_de_archivo"
            ? "Fecha de descubrimiento aproximada: el proceso solo aparece en corridas derivadas."
            : "La fecha de descubrimiento se conserva aunque el proceso se vuelva a encontrar."}
          {p.review_entry_basis === "anterior_al_registro"
            ? " Ya requería atención cuando empezó el registro; la fecha exacta no se puede reconstruir."
            : ""}
        </p>
      </article>
      {p.attention && (
        <article className="card">
          <h2>Por qué revisarlo</h2>
          <p>
            <strong>{p.attention.signal}</strong> · {p.attention.reason}
          </p>
          {p.attention.clauses.map((c, i) => (
            <blockquote key={i}>
              p. {c.page ?? "?"} · {c.text}
            </blockquote>
          ))}
          {!!p.attention.missing_documents.length && (
            <p>Documentos faltantes: {p.attention.missing_documents.join(", ")}</p>
          )}
        </article>
      )}
      <article className="card">
        <h2>Conclusión del clasificador</h2>
        <p>
          Estado formal: {a?.status ? (formalLabels[a.status] ?? a.status) : "Sin análisis"}
          {a?.reason ? ` (${a.reason})` : ""} · Hallazgo:{" "}
          {a?.finding ? (groupLabels[a.finding] ?? a.finding) : "—"}
          {a?.finding_derived ? " (derivado)" : ""}
        </p>
        <p className="small">
          {a?.method ?? ""} {a?.file ? `· ${a.file}` : ""}{" "}
          {a?.refresh ? `· actualización: ${a.refresh.decision}` : ""}
        </p>
        {a?.primary_coverage?.map((c) => (
          <p key={c.document}>
            Rector leído: {c.document} · {c.seen} de {c.total} páginas
            {c.pending_pages?.length ? (
              <span className="small">
                {" "}
                · faltan las páginas {c.pending_pages.join(", ")}
                {c.stop_reason ? ` (${readingStops[c.stop_reason] ?? c.stop_reason})` : ""}. La
                falta de lectura nunca se toma como ausencia de exigencia.
              </span>
            ) : null}
          </p>
        ))}
        {a?.waivers?.map((w, i) => (
          <blockquote key={`w${i}`}>
            Declaración favorable p. {w.page}: {w.excerpt}
          </blockquote>
        ))}
        {a?.indications?.map((w, i) => (
          <blockquote key={`i${i}`}>
            Indicio p. {w.page}: {w.excerpt}
          </blockquote>
        ))}
        {p.analysis_previous && (
          <p className="small">
            Resultado anterior: {p.analysis_previous.status} ·{" "}
            {groupLabels[p.analysis_previous.finding ?? ""] ?? p.analysis_previous.finding}
          </p>
        )}
      </article>
      <article className="card">
        <h2>Comercial y procedimiento</h2>
        {p.budget && (
          <p>
            Cuantía: {p.budget.amount_cop ? money(p.budget.amount_cop) : "por verificar"} ·{" "}
            {budgetLabels[p.budget.status]} (límite: menor de {money(p.budget.limit_cop)})
          </p>
        )}
        {!!p.exclusion_reasons?.length && (
          <p>
            Fuera de las oportunidades operativas por:{" "}
            {p.exclusion_reasons.map((r) => exclusionLabels[r] ?? r).join(", ")}
          </p>
        )}
        {p.pending_reason && (
          <p>Estado documental: {pendingLabels[p.pending_reason] ?? p.pending_reason}</p>
        )}
        <p>
          Categoría: {p.commercial.category ?? p.commercial.exclusion ?? "—"} · Prioridad{" "}
          {p.commercial.priority ?? "—"} · {p.commercial.confidence ?? ""}
        </p>
        <p>
          Naturaleza: {p.procedure?.nature ?? "—"}
          {p.procedure?.reason ? ` · ${p.procedure.reason}` : ""} · Estado del proveedor:{" "}
          {p.provider_status ?? "—"}
        </p>
        <p>
          Documentos: {documentLabels[p.documents_status] ?? p.documents_status}
          {rectors.map((d) => (
            <span key={d.document_id}>
              {" "}
              · Rector «{d.name}»{" "}
              {d.held ? "descargado" : d.size_blocked ? "bloqueado por tamaño" : "pendiente"}
              {d.displayed_size ? ` (${d.displayed_size})` : ""}
            </span>
          ))}
        </p>
        <p className="small">
          Corridas: {p.runs.map((r) => r.run).join(", ")} · Origen:{" "}
          {p.origin === "manual_import" ? "importación manual" : "descubrimiento"}
        </p>
      </article>
      <LabelEditor key={`label-${p.key}`} processKey={p.key} human={p.human} />
      <article className="card">
        <h2>Revisiones humanas ({p.human_reviews.length})</h2>
        {p.human_reviews.length === 0 && <p>Sin revisiones registradas.</p>}
        {p.human_reviews.map((r, i) => (
          <p key={r.review_id ?? i}>
            {r.recorded_on} · {r.reviewer} · {r.observation ? experienceLabels[r.observation] : "—"}{" "}
            · {r.commercial_assessment ? commercialLabels[r.commercial_assessment] : "—"}
            {r.note ? ` · ${r.note}` : ""}
            {r.evidence?.length ? ` · evidencia: ${r.evidence.join("; ")}` : ""}
            {superseded.has(r.review_id ?? "") ? " · sustituida por una revisión posterior" : ""}
          </p>
        ))}
      </article>
      <ReviewForm key={p.key} process={p} />
    </section>
  );
}

function NextLotCard() {
  const query = useQuery({ queryKey: ["nacional", "next-lot"], queryFn: nacionalApi.nextLot });
  if (!query.data?.available) return null;
  const recommended = query.data.lots.filter((lot) => lot.recommended);
  return (
    <details className="card">
      <summary>Propuesta de siguiente lote ({query.data.lots.length} lotes, no se ejecuta)</summary>
      <p className="small">
        Generada sin conexión. Cada lote requiere autorización expresa antes de cualquier operación.
      </p>
      {recommended.map((lot) => (
        <p key={lot.batch_sha256}>
          {lot.kind} · {lot.source_run} · {lot.items.length} procesos ·{" "}
          <code>{lot.batch_sha256}</code>
        </p>
      ))}
    </details>
  );
}

function List() {
  const [params, setParams] = useSearchParams();
  const client = useQueryClient();
  const view = params.get("view") ?? "attention";
  const showOldPending = params.get("show_old_document_pending") === "true";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [text, setText] = useState(params.get("q") ?? "");
  const [editing, setEditing] = useState<string | null>(null);
  const search = new URLSearchParams(params);
  search.set("view", view);
  search.set("page", String(page));
  search.delete("show_old_document_pending");
  if (!showOldPending) search.set("hide_old_document_pending", "true");
  const summary = useQuery({
    queryKey: ["nacional", "summary", showOldPending],
    queryFn: () => nacionalApi.summary(!showOldPending),
    // Sin reintentos automáticos: si el servicio local está apagado, el aviso aparece de
    // inmediato y el botón «Reintentar» queda a disposición del usuario.
    retry: false,
  });
  const query = useQuery({
    queryKey: ["nacional", "list", search.toString()],
    queryFn: () => nacionalApi.processes(search),
    enabled: !summary.isError,
    retry: 1,
  });
  const refresh = useMutation({
    mutationFn: nacionalApi.refresh,
    onSuccess: () => void client.invalidateQueries({ queryKey: ["nacional"] }),
  });
  const change = (key: string, value: string) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (value) next.set(key, value);
      else next.delete(key);
      next.delete("page");
      return next;
    });
  const options = summary.data?.options ?? {};
  const select = (key: string, title: string, values: Record<string, string>) => (
    <label>
      {title}
      <select value={params.get(key) ?? ""} onChange={(e) => change(key, e.target.value)}>
        <option value="">Todos</option>
        {Object.entries(values).map(([v, t]) => (
          <option key={v} value={v}>
            {t}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <section>
      <h1>UCa Nacional sin experiencia</h1>
      <p className="sub">
        Procesos nacionales SECOP I y II consolidados por identidad real. Solo datos almacenados:
        abrir, filtrar o ver un detalle no consulta Licitaciones.info ni descarga documentos. El
        estado formal del clasificador, el hallazgo y la revisión humana se muestran por separado.
      </p>
      {summary.isError && (
        <div className="card" role="alert">
          <h2>Servicio nacional no disponible</h2>
          <p>
            La API nacional local (puerto 8010) no responde. Esta pestaña muestra los datos de
            Eureka Nacional sólo cuando ese servicio está activo; el resto de Radar sigue
            funcionando con normalidad.
          </p>
          <p className="small">
            Para iniciarlo: <code>eureka_nacional.ps1 interfaz</code> en el worktree de Eureka
            Nacional.
          </p>
          <button className="btn" onClick={() => void summary.refetch()}>
            Reintentar
          </button>
        </div>
      )}
      {summary.data && (
        <p className="small">
          Panel generado para {summary.data.generated_for ?? "—"} · {summary.data.records} procesos
          · {summary.data.runs} corridas · perfil comercial {summary.data.commercial_profile}{" "}
          <button
            className="btn sm"
            disabled={refresh.isPending || summary.data.refreshing}
            onClick={() => refresh.mutate()}
          >
            {summary.data.refreshing ? "Regenerando…" : "Regenerar panel (sin conexión)"}
          </button>
        </p>
      )}
      {summary.data && <NacionalRun />}
      {summary.data && <NacionalDocuments />}
      {summary.data && <NacionalSecop1 />}
      {view === "new" && summary.data?.latest_discovery && (
        <p className="notice info" role="note">
          Procesos que Eureka encontró por primera vez en la última corrida (
          {when(summary.data.latest_discovery.started_at)}) y que superaron los filtros comerciales:{" "}
          {summary.data.latest_discovery.new_candidates.length} de{" "}
          {summary.data.latest_discovery.new_identities} procesos nuevos en total. Cada uno muestra
          su etiqueta real de hallazgo. «Nuevo» significa nuevo para Eureka, no publicado hoy.
        </p>
      )}
      {!params.get("sort") && (
        <p className="small">
          Orden:{" "}
          {view === "attention"
            ? "ingreso a revisión más reciente primero; si la fecha original de ingreso es desconocida, se usa la fecha de descubrimiento."
            : "descubrimiento más reciente primero."}
        </p>
      )}
      <nav className="filters" aria-label="Vistas">
        {Object.entries(views).map(([key, title]) => (
          <button
            key={key}
            className={`btn sm${key === view ? " primary" : ""}`}
            aria-pressed={key === view}
            onClick={() => change("view", key === "attention" ? "" : key)}
          >
            {title} ({summary.data?.views[key] ?? "…"})
          </button>
        ))}
      </nav>
      <form
        className="filters eureka-filters"
        onSubmit={(e) => {
          e.preventDefault();
          change("q", text);
        }}
      >
        <label>
          Buscar
          <input
            className="search"
            value={text}
            placeholder="Entidad, objeto o identidad SECOP"
            onChange={(e) => setText(e.target.value)}
          />
        </label>
        {select(
          "group",
          "Hallazgo",
          Object.fromEntries((options.group ?? []).map((g) => [g, groupLabels[g] ?? g])),
        )}
        {select(
          "department",
          "Departamento",
          Object.fromEntries((options.department ?? []).map((d) => [d, d])),
        )}
        {select(
          "category",
          "Categoría",
          Object.fromEntries((options.category ?? []).map((c) => [c, c])),
        )}
        {select("priority", "Prioridad", { A: "A", B: "B" })}
        {select("budget", "Cuantía", {
          eligible: `Menor de ${money(summary.data?.budget_policy?.limit_cop ?? 30000000)}`,
          unknown: "Por verificar",
          over_limit: "Igual o superior al límite",
        })}
        {select("review", "Revisión humana", {
          none: "Sin revisar",
          any: "Revisados",
          interesting: "Interesantes",
          not_interesting: "No interesantes",
          pending: "Pendientes",
        })}
        {select(
          "documents",
          "Documentos",
          Object.fromEntries((options.documents ?? []).map((d) => [d, documentLabels[d] ?? d])),
        )}
        {select("source", "Fuente", { secop2: "SECOP II", secop1: "SECOP I", other: "Otras" })}
        <label>
          Orden
          <select value={params.get("sort") ?? ""} onChange={(e) => change("sort", e.target.value)}>
            <option value="">Más recientes primero</option>
            {Object.entries(sorts).map(([v, t]) => (
              <option key={v} value={v}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label>
          <input
            type="checkbox"
            checked={params.get("urgent") === "true"}
            onChange={(e) => change("urgent", e.target.checked ? "true" : "")}
          />{" "}
          Solo urgentes (&lt; 6 h)
        </label>
        <label>
          <input
            type="checkbox"
            checked={showOldPending}
            onChange={(e) => change("show_old_document_pending", e.target.checked ? "true" : "")}
          />{" "}
          Mostrar pendientes documentales antiguos
        </label>
        <button className="btn">Buscar</button>
      </form>
      <NextLotCard />
      {query.isPending ? (
        <p role="status">Cargando procesos…</p>
      ) : query.isError ? (
        <div role="alert">
          No fue posible cargar los procesos nacionales. Verifique que la API nacional local esté
          activa.{" "}
          <button className="btn" onClick={() => void query.refetch()}>
            Reintentar
          </button>
        </div>
      ) : !query.data.items.length ? (
        <p role="status">No hay procesos con estos filtros.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Hallazgo</th>
                <th>Cierre</th>
                <th>Entidad / ubicación</th>
                <th>Objeto</th>
                <th>Presupuesto / modalidad</th>
                <th>Categoría</th>
                <th>Clasificador</th>
                <th>Revisión humana</th>
                <th>Documentos</th>
                <th>Fechas</th>
                <th>Expediente</th>
              </tr>
            </thead>
            <tbody>
              {query.data.items.map((row) => (
                <Fragment key={row.key}>
                  <tr>
                    <td>
                      <GroupBadge
                        group={row.group}
                        urgent={row.urgent}
                        isNew={row.new_in_latest_run}
                      />
                      {row.group.startsWith("human_") && (
                        <div className="small">
                          Hallazgo automático:{" "}
                          {row.finding ? (groupLabels[row.finding] ?? row.finding) : "sin análisis"}
                        </div>
                      )}
                      {row.attention && <div className="small">{row.attention.reason}</div>}
                      <button
                        type="button"
                        className="btn sm"
                        aria-expanded={editing === row.key}
                        onClick={() => setEditing(editing === row.key ? null : row.key)}
                      >
                        Cambiar etiqueta
                      </button>
                    </td>
                    <td>{when(row.deadline_at)}</td>
                    <td>
                      <Link to={`/eureka/nacional/${encodeURIComponent(row.key)}`}>{row.key}</Link>
                      <div className="small">{row.entity_name}</div>
                      <div className="small">
                        {[row.municipality, row.department].filter(Boolean).join(", ")}
                      </div>
                    </td>
                    <td>{(row.object ?? "").slice(0, 180)}</td>
                    <td>
                      {money(row.amount)}
                      {row.budget && row.budget.status !== "eligible" && (
                        <div>
                          <Badge tone={row.budget.status === "over_limit" ? "serious" : "review"}>
                            {budgetLabels[row.budget.status]}
                          </Badge>
                        </div>
                      )}
                      <div className="small">{row.modality ?? "—"}</div>
                    </td>
                    <td>
                      {row.procedure?.nature === "preparatory"
                        ? `Preparatorio: ${row.procedure.reason}`
                        : (row.commercial_category ?? row.commercial_exclusion ?? "—")}
                      <div className="small">
                        {row.commercial_priority ?? ""} {row.commercial_confidence ?? ""}
                      </div>
                    </td>
                    <td>{row.formal_status ? formalLabels[row.formal_status] : "Sin análisis"}</td>
                    <td>{humanText(row)}</td>
                    <td>
                      {documentLabels[row.documents_status] ?? row.documents_status}
                      {row.pending_reason && (
                        <div className="small">
                          {pendingLabels[row.pending_reason] ?? row.pending_reason}
                        </div>
                      )}
                    </td>
                    <td>
                      <TraceDates row={row} />
                    </td>
                    <td>
                      <SecopLink url={row.url} />
                    </td>
                  </tr>
                  {editing === row.key && (
                    <tr>
                      <td colSpan={11}>
                        <LabelEditor
                          processKey={row.key}
                          human={row.human}
                          onDone={() => setEditing(null)}
                        />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {query.data && query.data.total > 0 && (
        <Pagination
          page={page}
          pageSize={query.data.page_size}
          total={query.data.total}
          itemLabel="procesos"
          onPageChange={(next) =>
            setParams((current) => {
              const values = new URLSearchParams(current);
              values.set("page", String(next));
              return values;
            })
          }
        />
      )}
    </section>
  );
}

const readingStops: Record<string, string> = {
  document_ocr_budget: "tope de seguridad por documento",
  run_ocr_budget: "tope de seguridad de la ejecución; se completa en una nueva lectura",
  ocr_pass_failed: "falló el OCR de una página",
  extraction_failed: "no se pudo extraer el texto",
  explicit_requirement_found: "exigencia explícita encontrada",
  pages_exhausted: "páginas sin texto legible",
};

export function NacionalPage() {
  const { identity } = useParams();
  return identity ? <Detail identity={identity} /> : <List />;
}
