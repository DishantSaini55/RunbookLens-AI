import { lazy } from "react";
import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Empty } from "./components/ui";

// Each page is its own bundle, so the chart library loads only where charts are shown.
const Overview = lazy(() => import("./pages/Overview").then((m) => ({ default: m.Overview })));
const Copilot = lazy(() => import("./pages/Copilot").then((m) => ({ default: m.Copilot })));
const KnowledgeBase = lazy(() =>
  import("./pages/KnowledgeBase").then((m) => ({ default: m.KnowledgeBase })),
);
const Incidents = lazy(() => import("./pages/Incidents").then((m) => ({ default: m.Incidents })));
const Evaluation = lazy(() =>
  import("./pages/Evaluation").then((m) => ({ default: m.Evaluation })),
);
const SettingsPage = lazy(() =>
  import("./pages/Settings").then((m) => ({ default: m.SettingsPage })),
);

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Overview />} />
          <Route path="copilot/:conversationId?" element={<Copilot />} />
          <Route path="knowledge" element={<KnowledgeBase />} />
          <Route path="incidents/:reportId?" element={<Incidents />} />
          <Route path="evaluation" element={<Evaluation />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route
            path="*"
            element={
              <Empty title="This page does not exist">
                <Link to="/" className="underline">
                  Go to the overview
                </Link>
              </Empty>
            }
          />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
