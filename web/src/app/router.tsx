import { Navigate, createBrowserRouter, type RouteObject } from "react-router-dom";

import { LoginPage } from "../features/auth/LoginPage";
import { RunsPage } from "../features/analysis/RunsPage";
import { AssetsPage } from "../features/assets/AssetsPage";
import { KbIndexPage } from "../features/kbs/KbIndexPage";
import { MigrationKeyPage } from "../features/migration/MigrationKeyPage";
import { OverviewPage } from "../features/kbs/OverviewPage";
import { OpsPage } from "../features/ops/OpsPage";
import { OntologyPage } from "../features/ontology/OntologyPage";
import { ProductionPage } from "../features/production/ProductionPage";
import { ReleasePage } from "../features/release/ReleasePage";
import { SearchPage } from "../features/search/SearchPage";
import { WarehousePage } from "../features/warehouse/WarehousePage";
import { WarehouseAuthorizationCallbackPage } from "../features/warehouse/WarehouseAuthorizationCallbackPage";
import { AppShell } from "./AppShell";
import { RequireAuth } from "./RequireAuth";
import { RequireAdmin } from "./RequireAdmin";
import { KbLayout, RootRedirect } from "./kbRoute";

export const routes: RouteObject[] = [
  { path: "/login", element: <LoginPage /> },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppShell />,
        children: [
          { index: true, element: <RootRedirect /> },
          { path: "knowledge", element: <KbIndexPage /> },
          { path: "keys", element: <MigrationKeyPage /> },
          {
            path: "knowledge/:kbId",
            element: <KbLayout />,
            children: [
              { index: true, element: <Navigate to="overview" replace /> },
              { path: "overview", element: <OverviewPage /> },
              { path: "assets", element: <AssetsPage /> },
              { path: "production", element: <ProductionPage /> },
              { path: "ontology", element: <OntologyPage /> },
              { path: "search", element: <SearchPage /> },
              { path: "release", element: <ReleasePage /> },
            ],
          },
          { path: "warehouse", element: <WarehousePage /> },
          { path: "warehouse/authorize/callback", element: <WarehouseAuthorizationCallbackPage /> },
          { path: "runs", element: <RunsPage /> },
          {
            element: <RequireAdmin />,
            children: [{ path: "ops", element: <OpsPage /> }],
          },
          { path: "*", element: <Navigate to="/" replace /> },
        ],
      },
    ],
  },
];

export function createAppRouter() {
  return createBrowserRouter(routes);
}
