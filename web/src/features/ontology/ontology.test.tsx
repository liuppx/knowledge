import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch, type Handler } from "../../test/mockFetch";
import { loginAs, renderRoutes } from "../../test/render";
import { OntologyPage } from "./OntologyPage";

const routes = [{ path: "/knowledge/:kbId/ontology", element: <OntologyPage /> }];

const EMPTY_ONTOLOGY: Handler[] = [
  ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge/7/ontology/evidence" ? [] : undefined),
  ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge/7/ontology/objects" ? [] : undefined),
  ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge/7/ontology/relations" ? [] : undefined),
  ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge/7/ontology/assertions" ? [] : undefined),
  ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge/7/ontology/conflicts" ? [] : undefined),
];

describe("ontology workbench", () => {
  afterEach(() => vi.restoreAllMocks());

  it("creates a directed relation type with explicit endpoint types", async () => {
    loginAs();
    const calls = mockFetch([
      ...EMPTY_ONTOLOGY,
      ({ method, path, body }) => (method === "POST" && path === "/api/v2/public/knowledge/7/ontology/relations" ? {
        id: "relation-1",
        kb_id: 7,
        ...(body as object),
        created_by: "0x1234567890abcdef1234",
        created_at: "2026-11-29T00:00:00",
      } : undefined),
    ]);
    renderRoutes(routes, "/knowledge/7/ontology");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "关系类型" }));

    await user.type(await screen.findByLabelText("关系键"), "applies_to");
    await user.type(screen.getByLabelText("显示名称"), "适用于");
    await user.selectOptions(screen.getByLabelText("起点类型"), "contract");
    await user.selectOptions(screen.getByLabelText("终点类型"), "product");
    await user.click(screen.getByRole("button", { name: "创建关系类型" }));

    await waitFor(() => expect(calls.find((call) => call.url === "/api/v2/public/knowledge/7/ontology/relations" && call.method === "POST")?.body).toEqual({
      predicate_key: "applies_to",
      label: "适用于",
      subject_type: "contract",
      object_type: "product",
    }));
    expect(await screen.findByText("关系类型已创建")).toBeInTheDocument();
  });

  it("uses source-oriented language for ontology references", async () => {
    loginAs();
    mockFetch(EMPTY_ONTOLOGY);
    renderRoutes(routes, "/knowledge/7/ontology");
    const user = userEvent.setup();

    expect(screen.getByRole("button", { name: "来源依据" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "来源依据" }));

    expect(await screen.findByRole("heading", { name: "登记来源依据" })).toBeInTheDocument();
    expect(screen.getByText("还没有来源依据")).toBeInTheDocument();
    expect(screen.queryByText(/Evidence/)).toBeNull();
  });

  it("renders evidence-backed relation assertions and review history", async () => {
    loginAs();
    mockFetch([
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge/7/ontology/relations" ? [{ id: "rel-1", kb_id: 7, predicate_key: "applies_to", label: "适用于", subject_type: "contract", object_type: "product", created_by: "owner", created_at: "2026-11-29T00:00:00" }] : undefined),
      ({ method, path }) => (method === "GET" && path === "/api/v2/public/knowledge/7/ontology/assertions" ? [{
        id: "assertion-1",
        kb_id: 7,
        relation_type_id: "rel-1",
        predicate_key: "applies_to",
        predicate_label: "适用于",
        subject_id: "contract-1",
        subject_type: "contract",
        subject_label: "Supply Agreement",
        object_id: "product-1",
        object_type: "product",
        object_label: "Widget A",
        valid_from: "2026-11-01T00:00:00",
        valid_to: null,
        observed_at: "2026-11-29T00:00:00",
        status: "accepted",
        confidence: 0.92,
        evidence: { id: 3, uri: "https://example.test/agreement", source_version: "v1", locator: "2.1", checksum: "", created_by: "owner", created_at: "2026-11-29T00:00:00" },
        created_by: "owner",
        created_at: "2026-11-29T00:00:00",
        reviews: [{ id: 4, status: "accepted", rationale: "Signed agreement lists the product.", evidence_id: 3, reviewed_by: "owner", reviewed_at: "2026-11-29T00:00:00" }],
      }] : undefined),
      ...EMPTY_ONTOLOGY,
    ]);
    renderRoutes(routes, "/knowledge/7/ontology?tab=assertions");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /断言审核/ }));

    expect(await screen.findByText("Supply Agreement")).toBeInTheDocument();
    expect(screen.getByText("Widget A")).toBeInTheDocument();
    expect(screen.getByText(/来源依据 #3/)).toBeInTheDocument();
    expect(screen.getByText("Signed agreement lists the product.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "https://example.test/agreement" })).toHaveAttribute("href", "https://example.test/agreement");
  });
});
