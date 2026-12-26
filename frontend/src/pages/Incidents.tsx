import { FileText, Plus, Siren, Trash2 } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { NavLink, useNavigate, useParams } from "react-router-dom";
import { IncidentReportView } from "../components/IncidentReport";
import {
  Button,
  ConfirmDialog,
  cx,
  Field,
  LoadError,
  Loading,
  Notice,
  PageHeader,
  Panel,
} from "../components/ui";
import { useResource } from "../hooks/useResource";
import { api } from "../services/api";
import type { IncidentSummary } from "../types/api";
import { formatDate } from "../utils/format";

const MAX_LOG = 200_000;

export function Incidents() {
  const { reportId } = useParams();
  const navigate = useNavigate();
  const history = useResource("incidents", api.incidents);
  const report = useResource(reportId ?? null, () => api.incident(reportId!));
  const [deleting, setDeleting] = useState<IncidentSummary>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function remove() {
    if (!deleting) return;
    setBusy(true);
    setError(undefined);
    try {
      await api.deleteIncident(deleting.id);
      if (deleting.id === reportId) navigate("/incidents");
      setDeleting(undefined);
      void history.reload();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Incidents"
        description="Describe an incident and paste its logs. Steps link to your documents, and anything the documents do not contain is marked. Nothing is executed."
        actions={
          reportId && (
            <Button icon={Plus} onClick={() => navigate("/incidents")}>
              New report
            </Button>
          )
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_17rem]">
        {/* The form stays mounted, so opening an old report does not lose what was typed. */}
        <div className={cx("min-w-0", reportId && "hidden")}>
          <IncidentForm
            onCreated={(id) => {
              void history.reload();
              navigate(`/incidents/${id}`);
            }}
          />
        </div>
        {reportId && (
          <div className="min-w-0">
            {report.error ? (
              <LoadError error={report.error} retry={() => void report.reload()} />
            ) : report.data ? (
              <IncidentReportView key={reportId} incident={report.data} />
            ) : (
              <Loading label="Loading report" />
            )}
          </div>
        )}
        <Panel title="Report history">
          {history.error ? (
            <LoadError error={history.error} retry={() => void history.reload()} />
          ) : !history.data ? (
            <Loading />
          ) : history.data.length === 0 ? (
            <p className="text-sm text-muted">Finished reports will be listed here.</p>
          ) : (
            <ul className="-mx-2 max-h-[36rem] overflow-y-auto">
              {history.data.map((item) => (
                <li key={item.id} className="flex items-start">
                  <NavLink
                    to={`/incidents/${item.id}`}
                    className={({ isActive }) =>
                      cx(
                        "min-w-0 flex-1 rounded-md px-2 py-2 text-sm",
                        isActive ? "bg-accent-soft" : "hover:bg-sunken",
                      )
                    }
                  >
                    <span className="line-clamp-2 [overflow-wrap:anywhere]">{item.title}</span>
                    <span className="text-xs text-muted">{formatDate(item.created_at)}</span>
                  </NavLink>
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    aria-label={`Delete report: ${item.title}`}
                    title="Delete"
                    onClick={() => {
                      setError(undefined);
                      setDeleting(item);
                    }}
                  />
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
      {deleting && (
        <ConfirmDialog
          title="Delete this report?"
          action="Delete report"
          busy={busy}
          error={error}
          onConfirm={() => void remove()}
          onClose={() => setDeleting(undefined)}
        >
          “{deleting.title}” will be removed permanently.
        </ConfirmDialog>
      )}
    </>
  );
}

function IncidentForm({ onCreated }: { onCreated: (id: string) => void }) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [services, setServices] = useState("");
  const [logs, setLogs] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const file = useRef<HTMLInputElement>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const incident = await api.createIncident({
        title: title.trim(),
        description: description.trim(),
        logs,
        affected_services: services
          .split(",")
          .map((name) => name.trim())
          .filter(Boolean),
        document_ids: [],
      });
      setTitle("");
      setDescription("");
      setServices("");
      setLogs("");
      onCreated(incident.id);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function loadLog(picked: File | undefined) {
    if (!picked) return;
    if (picked.size > MAX_LOG) {
      setError("The log file is too long. Use the part around the incident, up to 200 KB.");
    } else {
      setError(undefined);
      setLogs(await picked.text());
    }
    if (file.current) file.current.value = "";
  }

  return (
    <Panel>
      <form onSubmit={(event) => void submit(event)} className="space-y-4">
        <Field label="Title">
          {(id) => (
            <input
              id={id}
              required
              minLength={3}
              maxLength={200}
              className="control"
              placeholder="Label printing fails at the Leeds depot"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          )}
        </Field>
        <Field label="What is happening?" hint="Symptoms, when it began, and what was tried.">
          {(id) => (
            <textarea
              id={id}
              required
              minLength={10}
              rows={5}
              maxLength={8000}
              className="control"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          )}
        </Field>
        <Field label="Affected services" hint="Optional. Separate names with commas.">
          {(id) => (
            <input
              id={id}
              className="control"
              value={services}
              onChange={(event) => setServices(event.target.value)}
            />
          )}
        </Field>
        <Field
          label="Logs"
          hint="Optional. Passwords and keys are removed before the text is stored or sent to the model."
        >
          {(id) => (
            <textarea
              id={id}
              rows={8}
              maxLength={MAX_LOG}
              spellCheck={false}
              className="control font-mono text-xs"
              value={logs}
              onChange={(event) => setLogs(event.target.value)}
            />
          )}
        </Field>
        {error && <Notice tone="bad">{error}</Notice>}
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary" icon={Siren} busy={busy}>
            {busy ? "Analyzing" : "Analyze incident"}
          </Button>
          <input
            ref={file}
            type="file"
            className="hidden"
            aria-label="Log file"
            accept=".log,.txt,.json,.csv"
            onChange={(event) => void loadLog(event.target.files?.[0])}
          />
          <Button icon={FileText} disabled={busy} onClick={() => file.current?.click()}>
            Load a log file
          </Button>
          {busy && (
            <span role="status" className="text-sm text-muted">
              Searching the documents and writing the report. A local model can take a minute.
            </span>
          )}
        </div>
      </form>
    </Panel>
  );
}
