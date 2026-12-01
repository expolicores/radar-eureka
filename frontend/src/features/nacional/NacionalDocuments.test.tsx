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
  expect(screen.getByText(/Requiere adquisición asistida \(SECOP I\)/)).toBeInTheDocument();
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

  expect(await screen.findByText("Detenido")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent(/Descargar documentos rectores/);
  expect(screen.getByRole("alert")).toHaveTextContent(/no se reintenta automáticamente/);
  expect(screen.getByText(/Acceso documental fallido/)).toBeInTheDocument();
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

  expect(await screen.findByText("Finalizado", {}, { timeout: 5000 })).toBeInTheDocument();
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
    deferred: twelve.slice(8).map((item) => ({ ...item, reason: "limite_operativo_del_lote" })),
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
    "13 pendientes elegibles · 8 en el próximo lote (máximo 8) · 4 quedan para lotes siguientes · 1 requieren intervención manual",
  );
  expect(screen.getByText(/Diferidos por límite del lote \(4\)/)).toBeInTheDocument();
  expect(screen.getAllByText(/diferido antes/)).toHaveLength(2);
  expect(screen.getByText(/Cuantía igual o superior al límite: 443/)).toBeInTheDocument();
  expect(screen.getAllByText(/Ya tiene revisión humana/)).toHaveLength(2); // count + row
});
