import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithProviders } from "../../test/render";
import { NacionalSecop1 } from "./NacionalSecop1";

afterEach(() => vi.unstubAllGlobals());

const HASH = "a".repeat(60) + "beef";
const documents = [
  {
    key: "secop1:26-13-14853913",
    constancia: "26-13-14853913",
    document: "Invitación",
    entity_name: "PERSONERÍA SABANALARGA",
    deadline_at: "2026-12-03T08:30:00-05:00",
    validity: "open",
    commercial_priority: "A",
  },
];
const queue = {
  run: "en01-secop1inv_33rywnj9_q1",
  batch_sha256: HASH,
  documents,
  already_attempted: 0,
  limits: { documents: 1, posts_per_document: 1, max_mib: 10, seconds_per_document: 12 },
};
const session = (stage: string, extra = {}) => ({
  session_id: "s1",
  run: queue.run,
  batch_sha256: HASH,
  documents,
  status: "ejecutando",
  stage,
  stage_label: stage,
  started_at: "2026-12-01T09:00:00-05:00",
  ...extra,
});

type Handler = (path: string) => { status?: number; body: unknown } | undefined;

function mockApi(handler: Handler) {
  const fetchMock = vi.fn((input: Request) => {
    const result = handler(new URL(input.url).pathname) ?? { status: 404, body: {} };
    return Promise.resolve(
      new Response(JSON.stringify(result.body), { status: result.status ?? 200 }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const postsTo = (fetchMock: ReturnType<typeof mockApi>, path: string) =>
  fetchMock.mock.calls.filter(
    ([r]) => r.method === "POST" && new URL(r.url).pathname === `/api/nacional${path}`,
  );

it("previews the queue with its digest before opening the login window", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/secop1/status")
      return { body: { active: false, session: null, queues: [queue] } };
    if (path === "/api/nacional/secop1/readiness")
      return { body: { ready: true, busy: false, queue, confirmation_id: "c1" } };
    if (path === "/api/nacional/secop1/start") return { status: 202, body: { started: true } };
    return undefined;
  });
  renderWithProviders(<NacionalSecop1 />);

  await userEvent.click(await screen.findByRole("button", { name: "Preparar adquisición" }));
  const dialog = await screen.findByRole("dialog", { name: "Preparar adquisición SECOP I" });
  expect(dialog).toHaveTextContent("aaaaaaaa…beef");
  expect(dialog).toHaveTextContent("un envío por documento");
  expect(dialog).toHaveTextContent("26-13-14853913");
  expect(postsTo(fetchMock, "/secop1/start")).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: "Abrir ventana de inicio de sesión" }));

  await waitFor(() => expect(postsTo(fetchMock, "/secop1/start")).toHaveLength(1));
  expect(await postsTo(fetchMock, "/secop1/start")[0]![0].clone().json()).toEqual({
    confirmation_id: "c1",
  });
});

it("asks the operator to log in personally and then sends only the readiness flag", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/secop1/status")
      return {
        body: { active: true, session: session("awaiting_manual_login"), queues: [] },
      };
    if (path === "/api/nacional/secop1/operator-ready")
      return { status: 202, body: { accepted: true } };
    return undefined;
  });
  renderWithProviders(<NacionalSecop1 />);

  expect(await screen.findByText(/Inicie sesión usted mismo/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Ya inicié sesión" }));
  await waitFor(() => expect(postsTo(fetchMock, "/secop1/operator-ready")).toHaveLength(1));
  expect(postsTo(fetchMock, "/secop1/confirm")).toHaveLength(0);
});

it("confirms exactly the digest that was shown", async () => {
  const fetchMock = mockApi((path) => {
    if (path === "/api/nacional/secop1/status")
      return {
        body: { active: true, session: session("awaiting_batch_confirmation"), queues: [] },
      };
    if (path === "/api/nacional/secop1/confirm") return { status: 202, body: { accepted: true } };
    return undefined;
  });
  renderWithProviders(<NacionalSecop1 />);

  await userEvent.click(
    await screen.findByRole("button", { name: /Confirmar lote aaaaaaaa…beef/ }),
  );
  await waitFor(() => expect(postsTo(fetchMock, "/secop1/confirm")).toHaveLength(1));
  expect(await postsTo(fetchMock, "/secop1/confirm")[0]![0].clone().json()).toEqual({
    batch_sha256: HASH,
  });
});

it("shows the outcome per document and the local analysis", async () => {
  mockApi((path) =>
    path === "/api/nacional/secop1/status"
      ? {
          body: {
            active: false,
            queues: [],
            session: {
              ...session("batch_done", { status: "finalizada" }),
              outcomes: [{ constancia: "26-13-14853913", outcome: "stored", reason: null }],
              analysis: "terminado",
              finished_at: "2026-12-01T09:05:00-05:00",
            },
          },
        }
      : undefined,
  );
  renderWithProviders(<NacionalSecop1 />);

  expect(await screen.findByText(/26-13-14853913: Rector adquirido/)).toBeInTheDocument();
  expect(screen.getByText(/Análisis local del rector: terminado/)).toBeInTheDocument();
});
