import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithProviders } from "../../test/render";
import { NacionalRun } from "./NacionalRun";

afterEach(() => vi.unstubAllGlobals());

const configuration = {
  scope: "nacional",
  sources: ["SECOP I", "SECOP II"],
  recent_days: 3,
  discovery_pages: 80,
  request_credits: 90,
  duration_seconds: 900,
  mode: "discovery_only",
};
const okChecks = ["edge", "tabs", "marker", "preflight", "session"].map((name) => ({
  name,
  ok: true,
}));
const ready = { ready: true, busy: false, checks: okChecks, configuration, confirmation_id: "c1" };
const notReady = {
  ready: false,
  busy: false,
  configuration,
  checks: [
    ...okChecks.slice(0, 4),
    {
      name: "session",
      ok: false,
      instruction: "Pase a mano el listado de Contratos a la página 2 y vuelva a comprobar.",
    },
  ],
};
const finished = {
  run_id: "20261128T230000",
  status: "finalizada",
  started_at: "2026-11-28T23:00:00-05:00",
  finished_at: "2026-11-28T23:04:00-05:00",
  pages: [
    { page: 1, received: 50 },
    { page: 2, received: 50 },
  ],
  notices_received: 100,
  credits_used: 2,
  runner_status: "discovery_completed",
  stop_reason: "page_budget",
  coverage: {
    window_start: "2026-11-25T23:00-05:00",
    oldest_published_seen: "2026-11-26T08:00-05:00",
    newest_published_seen: "2026-11-28T18:00-05:00",
  },
  window_covered: false,
  notices_discovered: 80,
  new_identities: 5,
  duplicates_known: 75,
  new_eligible: ["CO1.NTC.9"],
  panel_refreshed: true,
};
const stopped = {
  ...finished,
  status: "detenida",
  exit_code: 12,
  runner_status: "partial",
  error_codes: ["session_not_ready"],
  credits_used: 0,
};

type Handler = (path: string, method: string) => { status?: number; body: unknown } | undefined;

function mockApi(handler: Handler) {
  const fetchMock = vi.fn((input: Request) => {
    const path = new URL(input.url).pathname;
    const result = handler(path, input.method) ?? { status: 404, body: {} };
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

it("blocks the run and shows instructions when the session is not ready", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/run/status") return { body: { active: false, run: null } };
    if (path === "/api/nacional/run/readiness") return { body: notReady };
    return undefined;
  });
  renderWithProviders(<NacionalRun />);

  await userEvent.click(await screen.findByRole("button", { name: "Buscar y analizar" }));

  expect(await screen.findByText("El navegador no está listo")).toBeInTheDocument();
  expect(screen.getByText(/Pase a mano el listado de Contratos/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Confirmar ejecución" })).not.toBeInTheDocument();
  expect(posts(fetchMock, "/run/start")).toHaveLength(0);
});

it("cancelling the confirmation never starts a run", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/run/status") return { body: { active: false, run: null } };
    if (path === "/api/nacional/run/readiness") return { body: ready };
    return undefined;
  });
  renderWithProviders(<NacionalRun />);

  await userEvent.click(await screen.findByRole("button", { name: "Buscar y analizar" }));
  expect(
    await screen.findByText(/Tope de seguridad: 80 páginas y 900 segundos/),
  ).toBeInTheDocument();
  expect(screen.getByText(/últimos 3 días/)).toBeInTheDocument();
  expect(screen.getByText(/no inventaría, no descarga/)).toBeInTheDocument();
  // «Buscar y analizar» announces the document analysis that will be offered afterwards.
  expect(
    screen.getByText(/se le presentará de inmediato el análisis documental/),
  ).toBeInTheDocument();
  expect(posts(fetchMock, "/run/readiness").length).toBeGreaterThan(0);
  expect(await posts(fetchMock, "/run/readiness")[0]![0].clone().json()).toEqual({ mode: "full" });
  await userEvent.click(screen.getByRole("button", { name: "Cancelar" }));

  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(posts(fetchMock, "/run/start")).toHaveLength(0);
});

it("a double click on confirm sends a single start with only the confirmation id", async () => {
  let started = false;
  const fetchMock = mockApi((path, method) => {
    if (path === "/api/nacional/run/status")
      return {
        body: started
          ? { active: true, run: { ...finished, status: "ejecutando", finished_at: undefined } }
          : { active: false, run: null },
      };
    if (path === "/api/nacional/run/readiness") return { body: ready };
    if (path === "/api/nacional/run/start" && method === "POST") {
      started = true;
      return { status: 202, body: { started: true, run_id: "r1" } };
    }
    return undefined;
  });
  renderWithProviders(<NacionalRun />);

  await userEvent.click(await screen.findByRole("button", { name: "Buscar y analizar" }));
  const confirm = await screen.findByRole("button", { name: "Confirmar ejecución" });
  await userEvent.dblClick(confirm);

  expect(await screen.findByText("Ejecutando")).toBeInTheDocument();
  const starts = posts(fetchMock, "/run/start");
  expect(starts).toHaveLength(1);
  expect(await starts[0]![0].clone().json()).toEqual({ confirmation_id: "c1" });
  expect(starts[0]![0].headers.get("X-Eureka-Nacional")).toBe("1");
  expect(screen.getByRole("button", { name: "Búsqueda nacional en curso…" })).toBeDisabled();
});

it("an active run disables the button and shows live progress", async () => {
  mockApi((path) =>
    path === "/api/nacional/run/status"
      ? {
          body: {
            active: true,
            run: { ...finished, status: "ejecutando", finished_at: undefined },
          },
        }
      : undefined,
  );
  renderWithProviders(<NacionalRun />);

  expect(await screen.findByRole("button", { name: "Búsqueda nacional en curso…" })).toBeDisabled();
  expect(screen.getByText(/Páginas procesadas: 2 · avisos recibidos: 100/)).toBeInTheDocument();
});

it("a server conflict is reported without retrying", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/run/status") return { body: { active: false, run: null } };
    if (path === "/api/nacional/run/readiness") return { body: ready };
    if (path === "/api/nacional/run/start")
      return { status: 409, body: { started: false, reason: "corrida_activa" } };
    return undefined;
  });
  renderWithProviders(<NacionalRun />);

  await userEvent.click(await screen.findByRole("button", { name: "Buscar y analizar" }));
  await userEvent.click(await screen.findByRole("button", { name: "Confirmar ejecución" }));

  expect(
    await screen.findByText(/ya hay una en curso o la confirmación venció/),
  ).toBeInTheDocument();
  expect(posts(fetchMock, "/run/start")).toHaveLength(1);
});

it("an executor error keeps the result and explains the reason", async () => {
  mockApi((path) =>
    path === "/api/nacional/run/status" ? { body: { active: false, run: stopped } } : undefined,
  );
  renderWithProviders(<NacionalRun />);

  expect(await screen.findByText("Detenida")).toBeInTheDocument();
  expect(screen.getByText(/La sesión no estaba lista al iniciar/)).toBeInTheDocument();
  expect(screen.getByText(/no se reintenta automáticamente/)).toBeInTheDocument();
});

it("a finished run shows counts and never claims an uncovered window", async () => {
  mockApi((path) =>
    path === "/api/nacional/run/status" ? { body: { active: false, run: finished } } : undefined,
  );
  renderWithProviders(<NacionalRun />);

  expect(await screen.findByText("Finalizada")).toBeInTheDocument();
  expect(
    screen.getByText(/5 nuevos · 75 ya conocidos · 1 nuevos que superaron los filtros comerciales/),
  ).toBeInTheDocument();
  expect(screen.getByText(/créditos: 2/)).toBeInTheDocument();
  expect(screen.getByText(/no alcanzó el inicio de la ventana de 3 días/)).toBeInTheDocument();
  expect(
    screen.queryByText("La paginación alcanzó el inicio de la ventana de 3 días."),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Ver el nuevo" })).toHaveAttribute(
    "href",
    "/eureka/nacional?view=new",
  );
  expect(screen.getByRole("link", { name: "Abrir «Requieren atención»" })).toHaveAttribute(
    "href",
    "/eureka/nacional",
  );
});

it("the panel is reloaded when an observed run finishes", async () => {
  let calls = 0;
  const fetchMock = mockApi((path) => {
    if (path !== "/api/nacional/run/status") return undefined;
    calls += 1;
    return calls === 1
      ? {
          body: {
            active: true,
            run: { ...finished, status: "ejecutando", finished_at: undefined },
          },
        }
      : { body: { active: false, run: finished } };
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const spy = vi.spyOn(queryClient, "invalidateQueries");
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <NacionalRun />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  expect(await screen.findByText("Finalizada", {}, { timeout: 5000 })).toBeInTheDocument();
  await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["nacional"] }));
  // The Regional backend is never involved.
  for (const [request] of fetchMock.mock.calls) {
    expect(new URL(request.url).pathname.startsWith("/api/nacional/")).toBe(true);
  }
});

it("shows the feed freshness note with real dates, without claiming a failure", async () => {
  mockApi((path) =>
    path === "/api/nacional/run/status"
      ? {
          body: {
            active: false,
            run: {
              ...finished,
              freshness: {
                level: "informativo",
                message:
                  "El aviso más reciente recibido es del viernes 27-11-2026 18:25, 31,1 h antes del inicio de la búsqueda (domingo 29-11-2026 01:30). Según nuestro historial, conviene repetir la búsqueda un día hábil después de las 09:00 (recomendación basada en el historial, no una garantía).",
              },
            },
          },
        }
      : undefined,
  );
  renderWithProviders(<NacionalRun />);

  const note = await screen.findByLabelText("Frescura del feed");
  expect(note).toHaveTextContent("Frescura del feed.");
  expect(note).toHaveTextContent("viernes 27-11-2026 18:25");
  expect(note).toHaveTextContent("31,1 h");
  expect(note).not.toHaveTextContent(/falló/);
  expect(note).toHaveAttribute("role", "note");
});

it("an abnormal delay during business hours is an alert", async () => {
  mockApi((path) =>
    path === "/api/nacional/run/status"
      ? {
          body: {
            active: false,
            run: {
              ...finished,
              freshness: {
                level: "advertencia",
                message:
                  "El aviso más reciente recibido es del viernes 27-11-2026 18:25. La fuente podría estar pendiente de actualización; esto no indica por sí solo una falla del proveedor.",
              },
            },
          },
        }
      : undefined,
  );
  renderWithProviders(<NacionalRun />);

  const alert = await screen.findByLabelText("Frescura del feed");
  expect(alert).toHaveAttribute("role", "alert");
  expect(alert).toHaveTextContent("Atraso anormal del feed.");
  expect(alert).toHaveTextContent("podría estar pendiente de actualización");
});

it("reports the uncovered part of the window and offers to continue from the next page", async () => {
  const partial = {
    ...finished,
    output_run: "en01-m1fwa9jv",
    coverage: {
      ...finished.coverage,
      pagination_depth_reached_window_start: false,
      covered_back_to: "2026-12-02T14:44-05:00",
      uncovered_hours: 3,
      uncovered_fraction: 0.041,
      next_page: 19,
      continuable: true,
    },
  };
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/run/status") return { body: { active: false, run: partial } };
    if (path === "/api/nacional/run/readiness")
      return {
        body: {
          ...ready,
          configuration: {
            ...configuration,
            intent: "continue",
            continuation_of: "en01-m1fwa9jv",
            start_page: 19,
            uncovered_hours: 3,
          },
        },
      };
    return undefined;
  });
  renderWithProviders(<NacionalRun />);

  const note = await screen.findByRole("note", { name: "Cobertura incompleta" });
  expect(note).toHaveTextContent("faltan 3 h (4 % de la ventana)");
  expect(note).toHaveTextContent("desde la página 19");
  expect(screen.getByText(/se alcanzó el tope de seguridad de páginas/)).toBeInTheDocument();
  await userEvent.click(
    screen.getByRole("button", { name: "Continuar descubrimiento (faltan 3 h)" }),
  );

  expect(await screen.findByText(/desde la página 19/, { selector: "li" })).toBeInTheDocument();
  expect(await posts(fetchMock, "/run/readiness")[0]![0].clone().json()).toEqual({
    mode: "continue",
  });
  expect(posts(fetchMock, "/run/start")).toHaveLength(0);
});

it("discovery only is a secondary, clearly identified option", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/run/status") return { body: { active: false, run: null } };
    if (path === "/api/nacional/run/readiness") return { body: ready };
    return undefined;
  });
  renderWithProviders(<NacionalRun />);

  await userEvent.click(await screen.findByRole("button", { name: "Solo descubrimiento" }));

  expect(await screen.findByText("Confirmar solo descubrimiento")).toBeInTheDocument();
  expect(screen.queryByText(/se le presentará de inmediato/)).not.toBeInTheDocument();
  expect(await posts(fetchMock, "/run/readiness")[0]![0].clone().json()).toEqual({
    mode: "discovery",
  });
});
