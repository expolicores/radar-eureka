/** Cliente de la API nacional local (solo lectura salvo el registro de revisiones). */
import { ApiError } from "../../api/client";

export type Human = {
  experience: string | null;
  commercial: string | null;
  reviewed: boolean;
  count: number;
};

export type Attention = {
  signal: string;
  clauses: { page: number | null; text: string | null; kind: string }[];
  coverage: { document: string; seen: number; total: number }[];
  missing_documents: string[];
  reason: string;
};

export type Procedure = { nature: string; reason: string | null; evidence: string | null };

export type ProcessSummary = {
  key: string;
  source: string;
  entity_name?: string;
  department?: string;
  municipality?: string;
  object?: string;
  amount?: string | number;
  modality?: string;
  deadline_at?: string;
  published_at?: string;
  validity: string;
  view: string;
  group: string;
  urgent: boolean;
  documents_status: string;
  url?: string | null;
  mpne_control: boolean;
  selected: boolean;
  origin: string;
  commercial_category?: string | null;
  commercial_priority?: string | null;
  commercial_confidence?: string | null;
  commercial_exclusion?: string | null;
  formal_status?: string | null;
  finding?: string | null;
  procedure?: Procedure;
  human: Human;
  attention?: Attention | null;
  first_seen_at?: string | null;
  first_seen_basis?: string | null;
  last_seen_at?: string | null;
  review_entered_at?: string | null;
  review_entry_basis?: string | null;
  new_in_latest_run?: boolean;
  budget?: Budget;
  exclusion_reasons?: string[];
  pending_reason?: string | null;
};

export type Budget = {
  status: "eligible" | "over_limit" | "unknown";
  amount_cop: number | null;
  limit_cop: number;
  policy?: string;
};

export type HumanReview = {
  review_id?: string;
  recorded_on?: string;
  reviewer?: string;
  observation?: string | null;
  commercial_assessment?: string | null;
  note?: string;
  evidence?: string[];
  documents_reviewed?: string[];
  supersedes?: string[];
};

export type ProcessDocument = {
  document_id: string;
  name?: string;
  role?: string;
  role_hint?: string | null;
  displayed_size?: string | null;
  held?: boolean;
  size_blocked?: boolean;
};

export type ProcessDetail = ProcessSummary & {
  codigo_proceso?: string;
  provider_status?: string;
  runs: { run: string; scope: string }[];
  commercial: { category?: string; priority?: string; confidence?: string; exclusion?: string };
  analysis?: {
    file?: string;
    method?: string;
    status?: string;
    reason?: string;
    finding?: string;
    finding_derived?: boolean;
    warnings?: string[];
    indications?: { page?: number; document?: string; excerpt?: string }[];
    waivers?: { page?: number; document?: string; excerpt?: string }[];
    primary_coverage?: {
      document: string;
      seen: number;
      total: number;
      pending_pages?: number[];
      stop_reason?: string | null;
    }[];
    refresh?: { file: string; decision: string };
  };
  analysis_previous?: { file?: string; status?: string; finding?: string; method?: string };
  documents: ProcessDocument[];
  human_reviews: HumanReview[];
};

export type ProcessPage = {
  items: ProcessSummary[];
  total: number;
  page: number;
  page_size: number;
};

export type Summary = {
  generated_for: string | null;
  runs: number;
  commercial_profile?: string;
  records: number;
  views: Record<string, number>;
  options: Record<string, string[]>;
  refreshing: boolean;
  network_requests: number;
  latest_discovery?: {
    run: string;
    started_at: string | null;
    new_identities: number;
    new_candidates: string[];
  } | null;
  review_entries_since?: string | null;
  budget_policy?: { version: string; limit_cop: number } | null;
};

export type NextLot = {
  available: boolean;
  generated_for?: string;
  lots: {
    position: number;
    recommended: boolean;
    kind: string;
    source_run: string;
    batch_sha256: string;
    items: { identity: string; deadline_at?: string; entity?: string; object?: string }[];
  }[];
  urgent_for_human_decision: { identity: string; deadline_at?: string; url?: string }[];
};

export type ReviewInput = {
  experience?: string;
  commercial?: string;
  note?: string;
  evidence?: string[];
  documents?: string[];
  date?: string;
  supersede?: boolean;
};

export type RunCheck = {
  name: string;
  ok: boolean;
  detail?: unknown;
  instruction?: string | null;
};

/** «full»: buscar y luego analizar; «discovery»: solo descubrimiento; «continue»: continuar. */
export type RunMode = "full" | "discovery" | "continue";

export type RunConfiguration = {
  scope: string;
  sources: string[];
  recent_days: number;
  discovery_pages: number;
  request_credits: number;
  duration_seconds: number;
  mode: string;
  intent?: RunMode;
  continuation_of?: string;
  start_page?: number;
  uncovered_hours?: number;
};

export type RunReadiness = {
  ready: boolean;
  busy: boolean;
  checks: RunCheck[];
  configuration: RunConfiguration;
  confirmation_id?: string;
  confirmation_expires_seconds?: number;
  reason?: string;
};

export type RunRecord = {
  run_id: string;
  status: "preparando" | "ejecutando" | "finalizada" | "detenida";
  started_at: string;
  finished_at?: string;
  pages: { page: number; received: number }[];
  notices_received: number;
  credits_used?: number | null;
  runner_status?: string | null;
  exit_code?: number;
  error?: string;
  error_codes?: string[];
  stop_reason?: string | null;
  stopped_by?: string;
  intent?: RunMode;
  continuation_of?: string | null;
  output_run?: string;
  coverage?: {
    window_start?: string;
    window_end?: string;
    oldest_published_seen?: string | null;
    newest_published_seen?: string | null;
    pagination_depth_reached_window_start?: boolean;
    covered_back_to?: string | null;
    uncovered_hours?: number;
    uncovered_fraction?: number;
    pages_read?: number;
    next_page?: number;
    continuable?: boolean;
  } | null;
  window_covered?: boolean;
  notices_discovered?: number;
  new_identities?: number;
  duplicates_known?: number;
  new_eligible?: string[];
  panel_refreshed?: boolean;
  freshness?: Freshness;
};

/** Frescura del feed calculada con metadatos guardados de la corrida (sin consultas). */
export type Freshness = {
  level: "al_dia" | "informativo" | "advertencia" | "sin_datos";
  message: string;
  newest_published?: string;
  started_at?: string;
  age_hours?: number;
  delay_vs_business_hours?: number;
  reference_business_moment?: string;
  business_hours?: boolean;
};

export type FlowItem = {
  key: string;
  source?: string;
  pending_reason?: string | null;
  previously_deferred?: boolean;
  source_run?: string;
  entity_name?: string;
  object?: string;
  department?: string;
  amount_cop?: number | null;
  deadline_at?: string | null;
  validity?: string;
  documents_status?: string;
  stage?: "inventario" | "rector" | "lectura" | "inventario_secop1" | "manual";
  reason?: string;
  batch?: number;
  commercial_priority?: string | null;
  closing_soon?: boolean;
  attachable?: boolean;
  url?: string | null;
};

export type Secop1Lot = { source_run: string; constancias: string[]; items: FlowItem[] };

export type FlowScope = "pending" | "run" | "urgent" | "secop2_lotes";

export type FlowPlan = {
  scope?: FlowScope;
  run?: string | null;
  batches?: number;
  secop1_lots?: Secop1Lot[];
  authorized?: {
    secop2_processes: number;
    secop2_batches: number;
    secop2_inventory_credits_max: number;
    secop2_inventory_credits_expected?: number;
    secop2_document_downloads_max: number;
    secop2_inventory_processes?: number;
    secop2_rereadings?: number;
    secop1_inventory_processes: number;
    secop1_inventory_lots: number;
    secop1_inventory_credits_max: number;
    secop1_document_downloads: number;
  };
  items: FlowItem[];
  deferred: FlowItem[];
  manual: FlowItem[];
  excluded: FlowItem[];
  urgent?: FlowItem[];
  // Cierres en menos de 6 h: no entran en los lotes automáticos; se analizan solo si el
  // operador los selecciona expresamente.
  urgent_selectable?: FlowItem[];
  // Autorización acotada: solo SECOP II, solo los procesos listados, como máximo N lotes.
  authorization?: {
    source: "secop2";
    max_batches: number;
    selected: string[];
    omitted: { key: string; reason: string }[];
  };
  counts: {
    pending_eligible: number;
    automatic: number;
    next_batch: number;
    deferred: number;
    manual: number;
    excluded: number;
    batches?: number;
    secop1_inventory?: number;
    urgent?: number;
    urgent_selectable?: number;
    by_source?: Record<string, number>;
  };
  excluded_by_reason: Record<string, number>;
  limits: Record<string, number>;
  needs_session: boolean;
  plan_sha256: string;
};

export type FlowReadiness = {
  plan: FlowPlan;
  busy: boolean;
  ready: boolean;
  checks: RunCheck[];
  confirmation_id?: string;
};

export type FlowStep = {
  name: string;
  label: string;
  status: "ejecutando" | "ok" | "fallido";
  started_at: string;
  finished_at?: string;
  exit_code?: number;
  error?: string;
};

export type FlowRecord = {
  flow_id: string;
  status:
    "ejecutando" | "finalizada" | "detenida" | "pausada" | "cancelada" | "detenida_por_solicitud";
  /** Status written in the stored file when it predates `detenida_por_solicitud`. */
  stored_status?: string;
  stop_reason?: string;
  completed_batches?: number[];
  cancel_reason?: string;
  pause_reason?: string;
  cancel_requested_at?: string;
  stop_after_batch_requested_at?: string;
  manual_rejection?: string;
  secop1_skipped?: { source_run: string; constancias: string[]; reason: string }[];
  unresolved?: { count: number; by_reason: Record<string, number> };
  current_batch?: number;
  batch_results?: { batch: number; outcomes: FlowRecord["outcomes"] }[];
  started_at: string;
  finished_at?: string;
  plan: FlowPlan;
  steps: FlowStep[];
  failed_step?: string;
  error?: string;
  outcomes?: {
    key: string;
    group?: string | null;
    documents_status?: string | null;
    pending_reason?: string | null;
  }[];
  panel_refreshed?: boolean;
};

export type FlowStatus = { active: boolean; flow: FlowRecord | null };

export type RunStatus = { active: boolean; run: RunRecord | null; stale_lock?: boolean };

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(new Request(new URL(`/api/nacional${path}`, location.origin), init));
  if (!response.ok) {
    let detail = "No fue posible consultar los datos nacionales";
    try {
      detail = ((await response.json()) as { detail?: string }).detail ?? detail;
    } catch {
      // cuerpo no JSON
    }
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

const writeHeaders = { "Content-Type": "application/json", "X-Eureka-Nacional": "1" };

export const nacionalApi = {
  summary: (hideOldPending = false) =>
    call<Summary>(hideOldPending ? "/summary?hide_old_document_pending=true" : "/summary"),
  processes: (params: URLSearchParams) => call<ProcessPage>(`/processes?${params}`),
  process: (key: string) => call<ProcessDetail>(`/processes/${encodeURIComponent(key)}`),
  nextLot: () => call<NextLot>("/next-lot"),
  review: (key: string, body: ReviewInput) =>
    call<{ process: ProcessDetail }>(`/reviews/${encodeURIComponent(key)}`, {
      method: "POST",
      headers: writeHeaders,
      body: JSON.stringify(body),
    }),
  refresh: () =>
    call<{ started: boolean }>("/refresh", { method: "POST", headers: writeHeaders, body: "{}" }),
  // Corrida nacional: el navegador solo envía la confirmación; comando y límites son del servidor.
  runStatus: () => call<RunStatus>("/run/status"),
  // Flujo documental: el servidor arma el plan; el navegador solo confirma el plan mostrado.
  documentsStatus: () => call<FlowStatus>("/documents/status"),
  // «urgent»: solo los procesos seleccionados (claves); el servidor valida y arma el plan.
  // «urgent» y «secop2_lotes»: solo los procesos seleccionados (claves) y, en el acotado, el
  // número máximo de lotes; el servidor valida y arma el plan.
  documentsReadiness: (scope: FlowScope = "pending", selected?: string[], batches?: number) =>
    call<FlowReadiness>("/documents/readiness", {
      method: "POST",
      headers: writeHeaders,
      body: JSON.stringify(
        scope === "urgent"
          ? { scope, selected: selected ?? [] }
          : scope === "secop2_lotes"
            ? { scope, selected: selected ?? [], batches: batches ?? 1 }
            : { scope },
      ),
    }),
  documentsStart: (confirmationId: string) =>
    call<{ started: boolean; flow_id?: string }>("/documents/start", {
      method: "POST",
      headers: writeHeaders,
      body: JSON.stringify({ confirmation_id: confirmationId }),
    }),
  documentsCancel: (afterBatch = false) =>
    call<{ accepted: boolean }>("/documents/cancel", {
      method: "POST",
      headers: writeHeaders,
      body: JSON.stringify(afterBatch ? { after_batch: true } : {}),
    }),
  /** Documento rector aportado por el operador: PDF en bruto, validado por el servidor. */
  documentsAttach: (key: string, file: Blob) =>
    call<{ started: boolean; reason?: string; flow_id?: string }>(
      `/documents/manual?key=${encodeURIComponent(key)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/pdf", "X-Eureka-Nacional": "1" },
        body: file,
      },
    ),
  runReadiness: (mode: RunMode = "full") =>
    call<RunReadiness>("/run/readiness", {
      method: "POST",
      headers: writeHeaders,
      body: JSON.stringify({ mode }),
    }),
  runStart: (confirmationId: string) =>
    call<{ started: boolean; run_id?: string }>("/run/start", {
      method: "POST",
      headers: writeHeaders,
      body: JSON.stringify({ confirmation_id: confirmationId }),
    }),
};

// ------------------------------------------------------------ SECOP I asistido

export type Secop1Document = {
  key: string;
  constancia: string;
  document?: string;
  displayed_size?: string | null;
  entity_name?: string;
  deadline_at?: string | null;
  validity?: string;
  commercial_priority?: string | null;
  human_reviewed?: boolean;
};

export type Secop1Queue = {
  run: string;
  batch_sha256: string;
  documents: Secop1Document[];
  already_attempted: number;
  limits: Record<string, number>;
};

export type Secop1Session = {
  session_id: string;
  run: string;
  batch_sha256: string;
  documents: Secop1Document[];
  status: "ejecutando" | "finalizada" | "detenida";
  stage?: string | null;
  stage_label?: string | null;
  final_stage?: string;
  reason?: string | null;
  posts_forwarded?: number;
  outcomes?: { constancia: string | null; outcome: string; reason?: string | null }[];
  analysis?: string;
  started_at: string;
  finished_at?: string;
};

export type Secop1Status = {
  active: boolean;
  session: Secop1Session | null;
  queues: Secop1Queue[];
};

const post = <T>(path: string, body: unknown = {}) =>
  call<T>(path, { method: "POST", headers: writeHeaders, body: JSON.stringify(body) });

export const secop1Api = {
  status: () => call<Secop1Status>("/secop1/status"),
  readiness: (run: string) =>
    post<{ ready: boolean; busy: boolean; queue?: Secop1Queue; confirmation_id?: string }>(
      "/secop1/readiness",
      { run },
    ),
  start: (confirmationId: string) =>
    post<{ started: boolean }>("/secop1/start", { confirmation_id: confirmationId }),
  operatorReady: () => post<{ accepted: boolean }>("/secop1/operator-ready"),
  confirm: (batchSha256: string) =>
    post<{ accepted: boolean }>("/secop1/confirm", { batch_sha256: batchSha256 }),
  stop: () => post<{ accepted: boolean }>("/secop1/stop"),
};
