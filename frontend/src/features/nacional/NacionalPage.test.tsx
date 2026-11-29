import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../../App";
import { renderWithProviders } from "../../test/render";

afterEach(() => vi.unstubAllGlobals());

const human = { experience: null, commercial: null, reviewed: false, count: 0 };
const durania = {
  key: "CO1.NTC.11292238",
  source: "secop2",
  entity_name: "CONCEJO DE DURANIA",
  department: "Norte de Santander",
  municipality: "Durania",
  object: "ADQUISICIÓN IMPRESORA MULTIFUNCIONAL",
  amount: "5500000",
  modality: "Contratación mínima cuantía",
  deadline_at: "2026-12-01T17:00:00-05:00",
  validity: "open",
  view: "open",
  group: "human_favorable",
  urgent: false,
  documents_status: "analizado",
  url: "https://community.secop.gov.co/Public/Tendering/OpportunityDetail/Index?noticeUID=CO1.NTC.11292238",
  mpne_control: true,
  selected: true,
  origin: "autonomous",
  commercial_category: "informatica",
  commercial_priority: "A",
  formal_status: "not_resolved",
  procedure: { nature: "contracting", reason: null, evidence: null },
  human: {
    experience: "no_experience_requirement_found",
    commercial: null,
    reviewed: true,
    count: 1,
  },
  attention: null,
};
const uncertain = {
  ...durania,
  key: "CO1.NTC.11285602",
  entity_name: "MUNICIPIO DE LOS PATIOS",
  group: "uncertain",
  urgent: true,
  mpne_control: false,
  human,
  attention: {
    signal: "Incertidumbre",
    clauses: [{ page: 5, text: "capacidad de experiencia", kind: "ocr_focalizado" }],
    coverage: [],
    missing_documents: ["Anexo 01"],
    reason: "El OCR focalizado encontró una mención de experiencia.",
  },
};
const summary = {
  generated_for: "2026-11-28T21:28-05:00",
  runs: 54,
  commercial_profile: "eureka-nacional-commercial-v4",
  records: 2025,
  views: { attention: 30, open: 203, validity_review: 42, history: 969, excluded: 811 },
  options: { group: ["human_favorable", "uncertain"], department: [], category: [], documents: [] },
  refreshing: false,
  network_requests: 0,
};

function mockApi(handler?: (url: URL, init?: RequestInit) => unknown) {
  const fetchMock = vi.fn((input: Request) => {
    const url = new URL(input.url);
    const custom = handler?.(url, input);
    if (custom !== undefined) return Promise.resolve(new Response(JSON.stringify(custom)));
    if (url.pathname === "/api/nacional/summary")
      return Promise.resolve(new Response(JSON.stringify(summary)));
    if (url.pathname === "/api/nacional/next-lot")
      return Promise.resolve(new Response(JSON.stringify({ available: false, lots: [] })));
    if (url.pathname === "/api/nacional/processes")
      return Promise.resolve(
        new Response(
          JSON.stringify({ items: [durania, uncertain], total: 2, page: 1, page_size: 25 }),
        ),
      );
    return Promise.resolve(new Response("{}", { status: 404 }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("shows the national tab with favorable human review first and uncertain cases visible", async () => {
  const fetchMock = mockApi();
  renderWithProviders(<App />, { route: "/eureka/nacional" });

  expect(
    await screen.findByRole("heading", { name: "UCa Nacional sin experiencia" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "UCa Nacional sin experiencia" })).toBeInTheDocument();
  const rows = await screen.findAllByRole("row");
  expect(
    within(rows[1]!).getByText("Favorable — confirmado por revisión humana"),
  ).toBeInTheDocument();
  expect(within(rows[1]!).getByText("No resuelto")).toBeInTheDocument();
  expect(within(rows[2]!).getByText("Hallazgo con incertidumbre")).toBeInTheDocument();
  expect(within(rows[2]!).getByText("Urgente")).toBeInTheDocument();
  expect(within(rows[1]!).getByRole("link", { name: "Abrir expediente SECOP" })).toHaveAttribute(
    "href",
    durania.url,
  );
  // Only the national local API is called: no Regional run, no provider.
  for (const [request] of fetchMock.mock.calls) {
    expect(new URL(request.url).pathname.startsWith("/api/nacional/")).toBe(true);
    expect(request.method).toBe("GET");
  }
});

it("sends filters and the view to the national API", async () => {
  const fetchMock = mockApi();
  renderWithProviders(<App />, { route: "/eureka/nacional" });
  await screen.findAllByRole("row");

  await userEvent.click(screen.getByRole("button", { name: /Histórico/ }));
  await userEvent.selectOptions(screen.getByLabelText("Prioridad"), "A");

  await waitFor(() => {
    const urls = fetchMock.mock.calls.map(([r]) => new URL(r.url));
    const last = urls.filter((u) => u.pathname === "/api/nacional/processes").at(-1)!;
    expect(last.searchParams.get("view")).toBe("history");
    expect(last.searchParams.get("priority")).toBe("A");
  });
});

it("registers a human review through the national mechanism", async () => {
  const detail = {
    ...uncertain,
    runs: [{ run: "en01-abu8_p7u", scope: "discovery" }],
    commercial: { category: "eventos", priority: "B" },
    analysis: { status: "not_resolved", finding: "uncertain", primary_coverage: [] },
    documents: [],
    human_reviews: [],
  };
  let posted: Record<string, unknown> | null = null;
  const fetchMock = mockApi((url, init) => {
    const request = init as unknown as Request;
    if (url.pathname === `/api/nacional/processes/${detail.key}`) return detail;
    if (url.pathname === `/api/nacional/reviews/${detail.key}` && request.method === "POST") {
      posted = {};
      return { process: detail };
    }
    return undefined;
  });
  renderWithProviders(<App />, { route: `/eureka/nacional/${detail.key}` });

  expect(await screen.findByText("Por qué revisarlo")).toBeInTheDocument();
  await userEvent.selectOptions(
    screen.getByLabelText("Conclusión sobre experiencia"),
    "requirement",
  );
  await userEvent.click(screen.getByRole("button", { name: "Guardar revisión" }));

  await waitFor(() => expect(posted).not.toBeNull());
  const post = fetchMock.mock.calls.map(([r]) => r).find((r) => r.method === "POST")!;
  expect(post.headers.get("X-Eureka-Nacional")).toBe("1");
  expect(await post.clone().json()).toMatchObject({ experience: "requirement" });
});

it("shows a notice when the national service is down without breaking navigation", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(new Response("proxy error", { status: 502 }))),
  );
  renderWithProviders(<App />, { route: "/eureka/nacional" });

  expect(
    await screen.findByRole(
      "heading",
      { name: "Servicio nacional no disponible" },
      { timeout: 5000 },
    ),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Merecen Revisión" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Operación" })).toBeInTheDocument();
});

const fresh = {
  ...durania,
  key: "CO1.NTC.11283587",
  entity_name: "MUNICIPIO NUEVO",
  group: "not_analyzed",
  documents_status: "sin_inventario",
  formal_status: null,
  human,
  new_in_latest_run: true,
  first_seen_at: "2026-11-29T01:30-05:00",
  last_seen_at: "2026-11-29T01:30-05:00",
  review_entered_at: null,
  review_entry_basis: null,
};
const older = {
  ...uncertain,
  first_seen_at: "2026-11-27T16:39-05:00",
  last_seen_at: "2026-11-29T01:30-05:00",
  review_entered_at: null,
  review_entry_basis: "anterior_al_registro",
};

it("lists the new candidates of the latest run with their traceability dates", async () => {
  const fetchMock = mockApi((url) => {
    if (url.pathname === "/api/nacional/summary")
      return {
        ...summary,
        views: { ...summary.views, new: 1 },
        latest_discovery: {
          run: "en01-ry402sng",
          started_at: "2026-11-29T01:30-05:00",
          new_identities: 78,
          new_candidates: [fresh.key],
        },
      };
    if (url.pathname === "/api/nacional/processes")
      return url.searchParams.get("view") === "new"
        ? { items: [fresh], total: 1, page: 1, page_size: 25 }
        : { items: [older], total: 1, page: 1, page_size: 25 };
    return undefined;
  });
  renderWithProviders(<App />, { route: "/eureka/nacional?view=new" });

  const rows = await screen.findAllByRole("row");
  // «Nuevo» is a separate badge; the label is the real finding state.
  expect(within(rows[1]!).getByText("Nuevo")).toBeInTheDocument();
  expect(within(rows[1]!).getByText("Pendiente de análisis documental")).toBeInTheDocument();
  expect(screen.getByText(/1 de 78 procesos nuevos en total/)).toBeInTheDocument();
  expect(screen.getByText(/descubrimiento más reciente primero/)).toBeInTheDocument();
  expect(within(rows[1]!).getByText(/Descubierto el 29\/11\/2026/)).toBeInTheDocument();
  expect(within(rows[1]!).getByText("Ingresó a revisión: Aún no")).toBeInTheDocument();
  expect(within(rows[1]!).getByText("Sin inventario")).toBeInTheDocument();
  expect(screen.getByText(/no publicado hoy/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Nuevos de la última corrida (1)" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const urls = fetchMock.mock.calls.map(([r]) => new URL(r.url));
  expect(
    urls.some(
      (u) => u.pathname === "/api/nacional/processes" && u.searchParams.get("view") === "new",
    ),
  ).toBe(true);

  await userEvent.click(screen.getByRole("button", { name: /Requieren atención/ }));
  expect(
    await screen.findByText("Ingresó a revisión: No disponible (anterior al registro)"),
  ).toBeInTheDocument();
  expect(screen.getByText(/Descubierto el 27\/11\/2026/)).toBeInTheDocument();
});

it("changes a label from the list through a human review with controlled supersede", async () => {
  const reviewed = { ...durania, human: { ...durania.human } };
  const posts: Record<string, unknown>[] = [];
  mockApi((url, init) => {
    const request = init as unknown as Request;
    if (url.pathname === `/api/nacional/reviews/${durania.key}` && request.method === "POST") {
      posts.push({});
      return { process: reviewed };
    }
    if (url.pathname === "/api/nacional/processes")
      return { items: [durania, uncertain], total: 2, page: 1, page_size: 25 };
    return undefined;
  });
  const fetchMock = vi.mocked(fetch);
  renderWithProviders(<App />, { route: "/eureka/nacional" });
  const rows = await screen.findAllByRole("row");

  // The automated finding stays visible next to the human label.
  expect(within(rows[1]!).getByText(/Hallazgo automático/)).toBeInTheDocument();
  await userEvent.click(within(rows[1]!).getByRole("button", { name: "Cambiar etiqueta" }));
  const form = screen.getByRole("form", { name: `Cambiar etiqueta de ${durania.key}` });
  // Same conclusion without a note would only duplicate the review.
  await userEvent.click(within(form).getByLabelText(/Confirmo que no exige experiencia/));
  expect(within(form).getByRole("button", { name: "Registrar conclusión" })).toBeDisabled();
  await userEvent.click(within(form).getByLabelText(/No se pudo determinar/));
  expect(within(form).getByText(/Sustituye tu conclusión anterior/)).toBeInTheDocument();
  await userEvent.type(within(form).getByLabelText(/Evidencia/), "Anexo 1 p. 4");
  await userEvent.click(within(form).getByRole("button", { name: "Sustituir conclusión" }));

  await waitFor(() => expect(posts).toHaveLength(1));
  const post = fetchMock.mock.calls.map(([r]) => r as Request).find((r) => r.method === "POST")!;
  expect(await post.clone().json()).toEqual({
    experience: "undetermined",
    note: "",
    evidence: ["Anexo 1 p. 4"],
    supersede: true,
  });
  await waitFor(() =>
    expect(screen.queryByRole("form", { name: /Cambiar etiqueta/ })).not.toBeInTheDocument(),
  );
});

it("uses the most recent first order by default and keeps the closing-date option", async () => {
  const fetchMock = mockApi();
  renderWithProviders(<App />, { route: "/eureka/nacional" });
  await screen.findAllByRole("row");

  expect(screen.getByText(/ingreso a revisión más reciente primero/)).toBeInTheDocument();
  const first = fetchMock.mock.calls
    .map(([r]) => new URL(r.url))
    .find((u) => u.pathname === "/api/nacional/processes")!;
  expect(first.searchParams.get("sort")).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("Orden"), "deadline");
  await waitFor(() => {
    const last = fetchMock.mock.calls
      .map(([r]) => new URL(r.url))
      .filter((u) => u.pathname === "/api/nacional/processes")
      .at(-1)!;
    expect(last.searchParams.get("sort")).toBe("deadline");
  });
});

it("shows old pending documents only on request and updates the view counts", async () => {
  const oldPending = {
    ...fresh,
    key: "old-pending",
    first_seen_at: "2026-11-26T23:59-05:00",
    new_in_latest_run: false,
  };
  const fetchMock = mockApi((url) => {
    const hidden = url.searchParams.get("hide_old_document_pending") === "true";
    if (url.pathname === "/api/nacional/summary")
      return { ...summary, views: { ...summary.views, open: hidden ? 2 : 3 } };
    if (url.pathname === "/api/nacional/processes") {
      const items = hidden ? [fresh, durania] : [fresh, oldPending, durania];
      return { items, total: items.length, page: 1, page_size: 25 };
    }
    return undefined;
  });
  renderWithProviders(<App />, { route: "/eureka/nacional?view=open&page=2" });
  const toggle = screen.getByRole("checkbox", { name: "Mostrar pendientes documentales antiguos" });
  expect(toggle).not.toBeChecked();
  expect(await screen.findByRole("link", { name: fresh.key })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: durania.key })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: oldPending.key })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Abiertos (2)" })).toBeInTheDocument();

  await userEvent.click(toggle);
  expect(await screen.findByRole("link", { name: oldPending.key })).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Abiertos (3)" })).toBeInTheDocument();
  const lastListRequest = fetchMock.mock.calls
    .map(([request]) => new URL(request.url))
    .filter((url) => url.pathname === "/api/nacional/processes")
    .at(-1)!;
  expect(lastListRequest.searchParams.get("page")).toBe("1");

  await userEvent.click(toggle);
  await waitFor(() =>
    expect(screen.queryByRole("link", { name: oldPending.key })).not.toBeInTheDocument(),
  );
  expect(screen.getByRole("link", { name: fresh.key })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: durania.key })).toBeInTheDocument();
});
