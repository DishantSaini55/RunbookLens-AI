import {
  FlaskConical,
  LayoutDashboard,
  Library,
  MessageSquareText,
  Settings,
  Siren,
} from "lucide-react";
import { Suspense, useEffect } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useResource } from "../hooks/useResource";
import { api } from "../services/api";
import { cx, Loading } from "./ui";

const LINKS = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/copilot", label: "Copilot", icon: MessageSquareText },
  { to: "/knowledge", label: "Knowledge base", icon: Library },
  { to: "/incidents", label: "Incidents", icon: Siren },
  { to: "/evaluation", label: "Evaluation", icon: FlaskConical },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function Layout() {
  const { pathname } = useLocation();
  const section = pathname.split("/")[1] ?? "";
  const providers = useResource(`providers-${section}`, api.providers);
  const { reload } = providers;
  useEffect(() => {
    const refresh = () => void reload();
    window.addEventListener("settings-saved", refresh);
    return () => window.removeEventListener("settings-saved", refresh);
  }, [reload]);
  const llm = providers.data?.llm;
  const state = providers.error
    ? { tone: "bg-bad", text: "Server offline", hint: providers.error.message }
    : !llm
      ? { tone: "bg-muted", text: "Checking model", hint: "" }
      : {
          tone: llm.available ? "bg-good" : "bg-bad",
          text: llm.available ? llm.model : "Model unavailable",
          hint: llm.detail,
        };
  const full = section === "copilot";

  return (
    <div className="flex h-dvh flex-col md:flex-row">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-surface focus:p-2"
      >
        Skip to content
      </a>
      <aside className="flex shrink-0 items-center gap-1 border-b border-line bg-surface p-2 md:w-52 md:flex-col md:items-stretch md:border-r md:border-b-0 md:p-3">
        <div className="hidden items-center gap-2 px-2 pt-1 pb-5 md:flex">
          <img src="/icon.svg" alt="" className="size-7" />
          <span className="font-semibold tracking-tight">RunbookLens</span>
        </div>
        <nav aria-label="Main" className="flex flex-1 gap-1 overflow-x-auto md:flex-col">
          {LINKS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              title={label}
              className={({ isActive }) =>
                cx(
                  "flex shrink-0 items-center gap-2.5 rounded-md px-2.5 py-2 text-sm",
                  isActive
                    ? "bg-accent-soft font-medium text-accent"
                    : "text-muted hover:bg-sunken hover:text-ink",
                )
              }
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              <span className="sr-only sm:not-sr-only">{label}</span>
            </NavLink>
          ))}
        </nav>
        <NavLink
          to="/settings"
          title={state.hint}
          className="flex shrink-0 items-center gap-2 rounded-md px-2.5 py-2 text-xs text-muted hover:bg-sunken"
        >
          <span className={cx("size-2 shrink-0 rounded-full", state.tone)} aria-hidden />
          <span className="sr-only truncate md:not-sr-only">{state.text}</span>
        </NavLink>
      </aside>
      <main id="main" className={cx("min-h-0 min-w-0 flex-1", !full && "overflow-y-auto")}>
        <div className={full ? "h-full" : "mx-auto max-w-6xl p-4 md:p-8"}>
          <Suspense fallback={<Loading />}>
            <Outlet />
          </Suspense>
        </div>
      </main>
    </div>
  );
}
