import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithProviders } from "../../test/render";
import { NacionalDocuments } from "./NacionalDocuments";

afterEach(() => vi.unstubAllGlobals());

const limits = {
  processes: 8,
  inventory_credits: 30,
  inventory_seconds: 360,
  document_max_mib: 10,
  document_seconds: 12,
  ocr_pages_per_governing_document: 12,
  ocr_extension_pages: 12,
  ocr_run_pages: 60,
  ocr_run_seconds: 360,
  retries: 0,
};
const plan = {
  source_run: "en01-ry402sng",
  items: [
    {
      key: "CO1.NTC.11283826",
      entity_name: "CONCEJO DE JARDÍN",
      department: "Antioquia",
      amount_cop: 21602827,
      deadline_at: "2026-11-30T14:00:00-05:00",
      object: "Compraventa de implementos de oficina",
      stage: "inventario",
    },
  ],
  deferred: [],
  manual: [
    {
      key: "secop1:26-13-14852528",
      entity_name: "OCAMONTE",
      amount_cop: 20804082,
      reason: "requiere_adquisicion_asistida",
    },
  ],
  excluded: [],
  counts: { pending_eligible: 2, automatic: 1, next_batch: 1, deferred: 0, manual: 1, excluded: 0 },
  excluded_by_reason: {},
  limits,
  needs_session: true,
  plan_sha256: "h",
};
const ready = {
  plan,
  busy: false,
  ready: true,
  checks: [{ name: "session", ok: true }],
  confirmation_id: "c1",
};
const step = (name: string, label: string, status: string) => ({
  name,
  label,
  status,
  started_at: "2026-11-30T10:00:00-05:00",
});

type Handler = (path: string, method: string) => { status?: number; body: unknown } | undefined;

function mockApi(handler: Handler) {
  const fetchMock = vi.fn((input: Request) => {
    const result = handler(new URL(input.url).pathname, input.method) ?? {
      status: 404,
      body: {},
    };
    return Promise.resolve(
      new Response(JSON.stringify(result.body), { status: result.status ?? 200 }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const posts = (fetchMock: ReturnType<typeof mockApi>, path: string) =>
  fetchMock.mock.calls.filter(
    ([r]) => r.method === "POST" && new URL(r.url).pathname === `/api/nacional${path}`,
  );

it("shows the plan with included and excluded processes before anything runs", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/documents/readiness") return { body: ready };
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos pendientes" }),
  );

  expect(await screen.findByText(/CO1.NTC.11283826/)).toBeInTheDocument();
  expect(screen.getByText(/Inventario → rector → análisis/)).toBeInTheDocument();
  expect(
    screen.getByText(/SECOP I inventariado: requiere adquisición asistida/),
  ).toBeInTheDocument();
  expect(screen.getByText(/sin reintentos/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cancelar" }));
  expect(posts(fetchMock, "/documents/start")).toHaveLength(0);
});

it("blocks the flow when the inventory needs a session that is not ready", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/documents/readiness")
      return {
        body: {
          ...ready,
          ready: false,
          confirmation_id: undefined,
          checks: [{ name: "session", ok: false, instruction: "Pase a la página 2" }],
        },
      };
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos pendientes" }),
  );

  expect(await screen.findByText(/El inventario necesita la sesión lista/)).toBeInTheDocument();
  expect(screen.getByText(/Pase a la página 2/)).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Confirmar análisis documental" }),
  ).not.toBeInTheDocument();
  expect(posts(fetchMock, "/documents/start")).toHaveLength(0);
});

it("a double click starts a single flow and sends only the confirmation id", async () => {
  let started = false;
  const fetchMock = mockApi((path, method) => {
    if (path === "/api/nacional/documents/status")
      return {
        body: started
          ? {
              active: true,
              flow: {
                flow_id: "f1",
                status: "ejecutando",
                started_at: "2026-11-30T10:00:00-05:00",
                plan,
                steps: [
                  step("inventario", "Inventariar documentos en Licitaciones.info", "ejecutando"),
                ],
              },
            }
          : { active: false, flow: null },
      };
    if (path === "/api/nacional/documents/readiness") return { body: ready };
    if (path === "/api/nacional/documents/start" && method === "POST") {
      started = true;
      return { status: 202, body: { started: true, flow_id: "f1" } };
    }
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos pendientes" }),
  );
  await userEvent.dblClick(
    await screen.findByRole("button", { name: "Confirmar análisis documental" }),
  );

  expect(await screen.findByText(/Inventariar documentos/)).toBeInTheDocument();
  const starts = posts(fetchMock, "/documents/start");
  expect(starts).toHaveLength(1);
  expect(await starts[0]![0].clone().json()).toEqual({ confirmation_id: "c1" });
  expect(screen.getByRole("button", { name: "Análisis documental en curso…" })).toBeDisabled();
});

it("a stopped flow keeps its result, names the failed step and never retries", async () => {
  mockApi((path) =>
    path === "/api/nacional/documents/status"
      ? {
          body: {
            active: false,
            flow: {
              flow_id: "f1",
              status: "detenida",
              started_at: "2026-11-30T10:00:00-05:00",
              finished_at: "2026-11-30T10:03:00-05:00",
              plan,
              failed_step: "descarga",
              steps: [
                step("inventario", "Inventariar documentos en Licitaciones.info", "ok"),
                {
                  ...step("descarga", "Descargar documentos rectores desde SECOP II", "fallido"),
                  exit_code: 1,
                },
              ],
              outcomes: [
                {
                  key: "CO1.NTC.11283826",
                  group: "not_analyzed",
                  pending_reason: "documento_inaccesible",
                },
              ],
            },
          },
        }
      : undefined,
  );
  renderWithProviders(<NacionalDocuments />);

  expect(await screen.findByText("Detenido por un fallo")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent(/Descargar documentos rectores/);
  expect(screen.getByRole("alert")).toHaveTextContent(/no se reintenta automáticamente/);
  expect(screen.getByText(/Rector inaccesible: aporte el PDF/)).toBeInTheDocument();
});

it("the panel reloads when an observed flow finishes", async () => {
  let calls = 0;
  const base = {
    flow_id: "f1",
    started_at: "2026-11-30T10:00:00-05:00",
    plan,
    steps: [step("analisis", "Analizar los documentos rectores (OCR local)", "ok")],
  };
  mockApi((path) => {
    if (path !== "/api/nacional/documents/status") return undefined;
    calls += 1;
    return calls === 1
      ? { body: { active: true, flow: { ...base, status: "ejecutando" } } }
      : { body: { active: false, flow: { ...base, status: "finalizada", panel_refreshed: true } } };
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const spy = vi.spyOn(queryClient, "invalidateQueries");
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <NacionalDocuments />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  expect(
    await screen.findByText("Autorización completada", {}, { timeout: 5000 }),
  ).toBeInTheDocument();
  await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["nacional"] }));
});

it("summarizes pending work: next batch, deferred for later lots, manual and excluded", async () => {
  const twelve = Array.from({ length: 12 }, (_, i) => ({
    key: `CO1.NTC.${100 + i}`,
    entity_name: `Entidad ${i}`,
    amount_cop: 5000000,
    deadline_at: "2026-12-04T15:00:00-05:00",
    object: "Papelería",
    stage: "inventario",
    previously_deferred: i < 2,
  }));
  const queued = {
    ...plan,
    items: twelve.slice(0, 8),
    deferred: twelve
      .slice(8)
      .map((item) => ({ ...item, reason: "limite_de_seguridad_de_la_autorizacion" })),
    excluded: [
      {
        key: "CO1.NTC.11292703",
        entity_name: "CONCEJO DE COCORNA",
        reason: "revision_humana_registrada",
      },
    ],
    counts: {
      pending_eligible: 13,
      automatic: 12,
      next_batch: 8,
      deferred: 4,
      manual: 1,
      excluded: 444,
    },
    excluded_by_reason: { cuantia_igual_o_superior_al_limite: 443, revision_humana_registrada: 1 },
  };
  mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/documents/readiness") return { body: { ...ready, plan: queued } };
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos pendientes" }),
  );

  expect(await screen.findByLabelText("Resumen de pendientes")).toHaveTextContent(
    "13 elegibles sin lectura documental · 8 SECOP II avanzan automáticamente · 0 SECOP I a inventariar · 1 requieren intervención humana · 4 fuera del máximo de seguridad",
  );
  expect(
    screen.getByText(/Fuera del máximo de seguridad de una autorización \(4\)/),
  ).toBeInTheDocument();
  expect(screen.getAllByText(/diferido antes/)).toHaveLength(2);
  expect(screen.getByText(/Cuantía igual o superior al límite: 443/)).toBeInTheDocument();
  expect(screen.getAllByText(/Ya tiene revisión humana/)).toHaveLength(2); // count + row
});

it("the run analysis lists every authorized operation and sends only the scope", async () => {
  const runPlan = {
    ...plan,
    scope: "run",
    batches: 3,
    items: Array.from({ length: 24 }, (_, i) => ({
      key: `CO1.NTC.${200 + i}`,
      entity_name: `Entidad ${i}`,
      amount_cop: 5000000,
      deadline_at: "2026-12-02T10:00:00-05:00",
      stage: "inventario",
      batch: Math.floor(i / 8) + 1,
      commercial_priority: i < 16 ? "A" : "B",
    })),
    secop1_lots: [
      {
        source_run: "en01-33rywnj9",
        constancias: ["26-13-14853913"],
        items: [
          { key: "secop1:26-13-14853913", entity_name: "PERSONERÍA", stage: "inventario_secop1" },
        ],
      },
    ],
    authorized: {
      secop2_processes: 24,
      secop2_batches: 3,
      secop2_inventory_credits_max: 90,
      secop2_inventory_credits_expected: 51,
      secop2_document_downloads_max: 24,
      secop2_inventory_processes: 24,
      secop1_inventory_processes: 1,
      secop1_inventory_lots: 1,
      secop1_inventory_credits_max: 1,
      secop1_document_downloads: 0,
    },
    limits: { ...limits, secop1_lot: 5, batches: 3 },
  };
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/documents/readiness") return { body: { ...ready, plan: runPlan } };
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos de esta corrida" }),
  );

  const authorized = await screen.findByLabelText("Operaciones autorizadas");
  expect(authorized).toHaveTextContent(
    "24 procesos SECOP II, procesados en 3 lote(s) técnico(s) de hasta 8",
  );
  expect(authorized).toHaveTextContent(
    "inventario de 24 (hasta 90 unidades internas, habitual ≈ 51)",
  );
  expect(authorized).toHaveTextContent("hasta 24 descargas de documento rector");
  expect(authorized).toHaveTextContent("Inventario de 1 procesos SECOP I");
  expect(authorized).toHaveTextContent("Sin descargas SECOP I");
  expect(authorized).toHaveTextContent("no son créditos de Licitaciones.info");
  expect(screen.getAllByText(/lote 3/).length).toBeGreaterThan(0);
  const request = posts(fetchMock, "/documents/readiness")[0]![0];
  expect(await request.clone().json()).toEqual({ scope: "run" });
});

it("a paused run explains the session step and that nothing is repeated", async () => {
  mockApi((path) =>
    path === "/api/nacional/documents/status"
      ? {
          body: {
            active: false,
            flow: {
              flow_id: "f2",
              status: "pausada",
              pause_reason: "sesion_requiere_intervencion:preflight_stale",
              started_at: "2026-12-01T08:00:00-05:00",
              finished_at: "2026-12-01T08:20:00-05:00",
              plan,
              steps: [step("inventario", "Inventariar documentos en Licitaciones.info", "ok")],
              batch_results: [{ batch: 1, outcomes: [] }],
            },
          },
        }
      : undefined,
  );
  renderWithProviders(<NacionalDocuments />);

  expect(await screen.findByText("Pausado: requiere su intervención")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent(/página 2/);
  expect(screen.getByRole("alert")).toHaveTextContent(/sin\s+repetir inventarios ni descargas/);
  expect(screen.getByText(/Lotes completados: 1/)).toBeInTheDocument();
});

it("closings within six hours are listed apart as urgent, with the public file", async () => {
  const urgentPlan = {
    ...plan,
    urgent: [
      {
        key: "secop1:26-13-14858127",
        entity_name: "ALCALDÍA",
        deadline_at: "2026-12-05T13:00:00-05:00",
        reason: "secop1_inventario_pendiente",
        closing_soon: true,
        url: "https://www.contratos.gov.co/consultas/detalleProceso.do?numConstancia=26-13-14858127",
      },
    ],
  };
  mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/documents/readiness")
      return { body: { ...ready, plan: urgentPlan } };
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos de esta corrida" }),
  );

  const urgent = await screen.findByRole("alert", { name: "Urgentes sin resolver" });
  expect(urgent).toHaveTextContent("1 proceso(s) cierran en menos de 6 horas");
  expect(urgent).toHaveTextContent("Cierra en menos de 6 h");
  expect(screen.getByRole("link", { name: "expediente" })).toHaveAttribute(
    "href",
    urgentPlan.urgent[0]!.url,
  );
});

it("urgent closings never take the automatic batches and are analysed only if selected", async () => {
  const soon = {
    key: "CO1.NTC.777",
    entity_name: "MUNICIPIO URGENTE",
    deadline_at: "2026-12-07T13:00:00-05:00",
    reason: "seleccion_manual_urgente",
    stage: "inventario",
    closing_soon: true,
  };
  const general = { ...plan, urgent: [soon], urgent_selectable: [soon] };
  const urgentOnly = { ...plan, scope: "urgent", items: [{ ...soon, batch: 1 }], urgent: [] };
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/documents/readiness") {
      const calls = posts(fetchMock, "/documents/readiness").length;
      return { body: { ...ready, plan: calls > 1 ? urgentOnly : general } };
    }
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos pendientes" }),
  );
  const urgent = await screen.findByRole("alert", { name: "Urgentes sin resolver" });
  expect(urgent).toHaveTextContent("No ocupan los lotes automáticos");
  const analyse = screen.getByRole("button", { name: "Analizar urgentes seleccionados (0)" });
  expect(analyse).toBeDisabled(); // nothing urgent is analysed without an explicit choice

  await userEvent.click(
    screen.getByRole("checkbox", { name: "Seleccionar CO1.NTC.777 para análisis urgente" }),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Analizar urgentes seleccionados (1)" }),
  );

  expect(
    await screen.findByRole("heading", { name: "Analizar urgentes seleccionados" }),
  ).toBeInTheDocument();
  const requests = posts(fetchMock, "/documents/readiness");
  expect(await requests[0]![0].clone().json()).toEqual({ scope: "pending" });
  expect(await requests[1]![0].clone().json()).toEqual({
    scope: "urgent",
    selected: ["CO1.NTC.777"],
  });
  expect(posts(fetchMock, "/documents/start")).toHaveLength(0);
});

it("a bounded authorization lists source, batches and processes, and sends only those", async () => {
  const item = (n: number, batch: number) => ({
    key: `CO1.NTC.${n}`,
    entity_name: `ENTIDAD ${n}`,
    deadline_at: "2026-12-09T09:00:00-05:00",
    stage: "inventario",
    batch,
  });
  const general = { ...plan, items: [item(1, 1), item(2, 2), item(3, 3)], batches: 3 };
  const boundedPlan = {
    ...plan,
    scope: "secop2_lotes",
    items: [item(1, 1), item(2, 2)],
    batches: 2,
    secop1_lots: [],
    authorization: {
      source: "secop2",
      max_batches: 2,
      selected: ["CO1.NTC.1", "CO1.NTC.2"],
      omitted: [{ key: "CO1.NTC.2", reason: "excede_los_lotes_autorizados" }],
    },
  };
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/documents/readiness") {
      const calls = posts(fetchMock, "/documents/readiness").length;
      return { body: { ...ready, plan: calls > 1 ? boundedPlan : general } };
    }
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos pendientes" }),
  );
  expect(await screen.findByLabelText("Número máximo de lotes SECOP II")).toHaveValue(2);
  await userEvent.click(screen.getByRole("button", { name: "Preparar autorización acotada" }));

  const scope = await screen.findByRole("status", { name: "Autorización acotada" });
  expect(scope).toHaveTextContent("Fuente autorizada: SECOP II · máximo 2 lote(s) técnico(s)");
  expect(scope).toHaveTextContent("Ningún inventario ni descarga SECOP I");
  expect(scope).toHaveTextContent("CO1.NTC.2 · Excede los lotes autorizados");
  expect(
    screen.getByRole("heading", { name: "Solo SECOP II: hasta 2 lote(s)" }),
  ).toBeInTheDocument();
  const requests = posts(fetchMock, "/documents/readiness");
  expect(await requests[1]![0].clone().json()).toEqual({
    scope: "secop2_lotes",
    selected: ["CO1.NTC.1", "CO1.NTC.2"],
    batches: 2,
  });
  expect(posts(fetchMock, "/documents/start")).toHaveLength(0); // nothing without confirming
});

it("an attachable process accepts the governing PDF and sends it raw, once", async () => {
  const attachPlan = {
    ...plan,
    manual: [
      {
        key: "CO1.NTC.555",
        entity_name: "MUNICIPIO",
        reason: "bloqueado_por_tamano",
        attachable: true,
      },
    ],
  };
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/documents/readiness")
      return { body: { ...ready, plan: attachPlan } };
    if (path === "/api/nacional/documents/manual")
      return { status: 202, body: { started: true, flow_id: "m1" } };
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);
  await userEvent.click(
    await screen.findByRole("button", { name: "Analizar documentos pendientes" }),
  );

  const input = await screen.findByLabelText("Aportar rector de CO1.NTC.555");
  const pdf = new File(["%PDF-1.4\n%%EOF"], "rector.pdf", { type: "application/pdf" });
  await userEvent.upload(input, pdf);

  await waitFor(() => expect(posts(fetchMock, "/documents/manual")).toHaveLength(1));
  const request = posts(fetchMock, "/documents/manual")[0]![0];
  expect(new URL(request.url).searchParams.get("key")).toBe("CO1.NTC.555");
  expect(request.headers.get("Content-Type")).toBe("application/pdf");
  expect(request.headers.get("X-Eureka-Nacional")).toBe("1");
  expect(posts(fetchMock, "/documents/start")).toHaveLength(0);
});

it("a running flow can be cancelled and a finished one never hides what is unresolved", async () => {
  let cancelled = false;
  const running = {
    flow_id: "f3",
    status: "ejecutando",
    started_at: "2026-12-05T12:00:00-05:00",
    current_batch: 2,
    plan: { ...plan, batches: 14 },
    steps: [step("inventario", "Inventariar documentos en Licitaciones.info", "ok")],
  };
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/documents/status")
      return cancelled
        ? {
            body: {
              active: false,
              flow: {
                ...running,
                status: "cancelada",
                finished_at: "2026-12-05T12:30:00-05:00",
                unresolved: { count: 90, by_reason: { no_iniciado: 90 } },
              },
            },
          }
        : { body: { active: true, flow: running } };
    if (path === "/api/nacional/documents/cancel") {
      cancelled = true;
      return { status: 202, body: { accepted: true } };
    }
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  expect(await screen.findByText(/Lote técnico 2 de 14/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cancelar análisis" }));

  expect(
    await screen.findByText("Cancelado: análisis interrumpido", {}, { timeout: 5000 }),
  ).toBeInTheDocument();
  expect(posts(fetchMock, "/documents/cancel")).toHaveLength(1);
  const pending = screen.getByRole("note", { name: "Pendientes de la autorización" });
  expect(pending).toHaveTextContent("90 proceso(s) de esta autorización siguen sin lectura");
  expect(pending).toHaveTextContent("Análisis documental aún no iniciado");
});

it("after «Buscar y analizar» the analysis of the run is presented for authorization", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/documents/status") return { body: { active: false, flow: null } };
    if (path === "/api/nacional/run/status")
      return {
        body: {
          active: false,
          run: {
            run_id: "r1",
            status: "finalizada",
            intent: "full",
            started_at: "2026-12-05T11:47:00-05:00",
            pages: [],
            notices_received: 540,
            new_eligible: ["CO1.NTC.1", "secop1:26-13-1"],
          },
        },
      };
    if (path === "/api/nacional/documents/readiness") return { body: ready };
    return undefined;
  });
  renderWithProviders(<NacionalDocuments />);

  const banner = await screen.findByRole("alert", { name: "Análisis documental pendiente" });
  expect(banner).toHaveTextContent("2 procesos nuevos aún no tienen análisis documental");
  expect(posts(fetchMock, "/documents/readiness")).toHaveLength(0); // nothing without the operator
  await userEvent.click(screen.getByRole("button", { name: "Revisar y autorizar el análisis" }));

  await waitFor(() => expect(posts(fetchMock, "/documents/readiness")).toHaveLength(1));
  expect(await posts(fetchMock, "/documents/readiness")[0]![0].clone().json()).toEqual({
    scope: "run",
  });
  expect(posts(fetchMock, "/documents/start")).toHaveLength(0);
});

it("a stop requested after a complete batch is shown as done, not as an error", async () => {
  mockApi((path) =>
    path === "/api/nacional/documents/status"
      ? {
          body: {
            active: false,
            flow: {
              flow_id: "20261205T235849",
              status: "detenida_por_solicitud",
              stored_status: "cancelada",
              stop_reason: "solicitud_del_operador_tras_completar_el_lote",
              completed_batches: [1],
              started_at: "2026-12-05T23:58:49-05:00",
              finished_at: "2026-12-06T00:07:24-05:00",
              stop_after_batch_requested_at: "2026-12-05T23:59:00-05:00",
              plan: { ...plan, batches: 14 },
              steps: [step("analisis", "Leer y clasificar", "ok")],
              batch_results: [{ batch: 1, outcomes: [] }],
              unresolved: { count: 100, by_reason: { no_iniciado: 86 } },
            },
          },
        }
      : undefined,
  );
  renderWithProviders(<NacionalDocuments />);

  expect(
    await screen.findByText("Detenido por su solicitud tras completar el lote"),
  ).toBeInTheDocument();
  const done = screen.getByRole("status");
  expect(done).toHaveTextContent("tras completar el lote 1, sin fallos");
  expect(screen.queryByText(/Cancelado/)).not.toBeInTheDocument();
  expect(screen.queryByText(/Detenido por un fallo/)).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
