import { Download } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { api } from "../services/api";
import type { Incident, ReportStep } from "../types/api";
import { formatDate, formatDuration } from "../utils/format";
import { CiteButton } from "./Markdown";
import { SourceCard } from "./SourceCard";
import { Badge, Notice, Panel } from "./ui";

export function IncidentReportView({ incident }: { incident: Incident }) {
  const { report, citations } = incident;
  const [open, setOpen] = useState<number | null>(null);
  const sources = useRef<HTMLElement>(null);

  function show(marker: number) {
    setOpen(marker);
    sources.current
      ?.querySelector(`[data-marker="${marker}"]`)
      ?.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  const cite = (markers: number[]) =>
    markers.map((marker) => <CiteButton key={marker} marker={marker} onCite={show} />);

  const steps = (title: string, items: ReportStep[], empty: string) => (
    <Section title={title}>
      {items.length ? (
        <ol className="list-decimal space-y-2 pl-5">
          {items.map((item, index) => (
            <li key={index} className="pl-1">
              <WithCode text={item.step} /> {cite(item.citations)}{" "}
              {!item.documented && <Badge tone="warn">Not in the documents</Badge>}
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-muted">{empty}</p>
      )}
    </Section>
  );
  const signals = report.log_signals;

  return (
    <Panel>
      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold [overflow-wrap:anywhere]">{incident.title}</h2>
          <p className="text-xs text-muted">
            {formatDate(incident.created_at)} · {incident.model} ·{" "}
            {formatDuration(incident.latency_ms)}
          </p>
        </div>
        <div className="flex gap-2">
          {(["pdf", "markdown"] as const).map((format) => (
            <a
              key={format}
              href={api.incidentExportUrl(incident.id, format)}
              download
              className="inline-flex items-center gap-2 rounded-md border border-line px-3 py-2 text-sm font-medium hover:bg-sunken"
            >
              <Download className="size-4" aria-hidden /> {format === "pdf" ? "PDF" : "Markdown"}
            </a>
          ))}
        </div>
      </header>
      <div className="space-y-6 text-[0.9375rem] leading-relaxed [overflow-wrap:anywhere]">
        {incident.status === "no_evidence" && (
          <Notice tone="warn">
            The documents hold nothing relevant to this incident, so no causes or steps are given.
          </Notice>
        )}
        <Section title="Summary">
          <p>
            <WithCode text={report.summary} />
          </p>
        </Section>
        <Section title="Impact">
          <p>
            <WithCode text={report.impact} />
          </p>
        </Section>
        {signals.lines > 0 && (
          <Section title="Found in the logs">
            <p>
              {signals.lines} lines
              {signals.first_timestamp &&
                ` from ${signals.first_timestamp} to ${signals.last_timestamp}`}
              {signals.error_codes.length > 0 && `. Codes: ${signals.error_codes.join(", ")}`}
            </p>
            {signals.top_errors.length > 0 && (
              <ul className="mt-2 space-y-1">
                {signals.top_errors.map(([message, count]) => (
                  <li key={message} className="flex gap-3 font-mono text-xs">
                    <span className="w-8 shrink-0 text-right text-muted">{count}×</span>
                    <span className="min-w-0">{message}</span>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        )}
        <Section title="Possible causes">
          {report.possible_causes.length ? (
            <ul className="space-y-2">
              {report.possible_causes.map((cause, index) => (
                <li key={index}>
                  <WithCode text={cause.cause} /> {cite(cause.citations)}{" "}
                  <Badge tone={cause.basis === "documented" ? "good" : "warn"}>
                    {cause.basis === "documented" ? "Documented" : "Inferred"}
                  </Badge>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted">No cause could be supported.</p>
          )}
        </Section>
        {steps(
          "Troubleshooting steps",
          report.troubleshooting_steps,
          "The documents describe no steps for this incident.",
        )}
        {steps(
          "Recovery and verification",
          report.recovery_and_verification,
          "The documents describe no recovery steps.",
        )}
        {steps(
          "Preventive measures",
          report.preventive_measures,
          "The documents describe no preventive measures.",
        )}
        {report.missing_information.length > 0 && (
          <Section title="Still unknown">
            <ul className="list-disc space-y-1 pl-5">
              {report.missing_information.map((item) => (
                <li key={item}>
                  <WithCode text={item} />
                </li>
              ))}
            </ul>
          </Section>
        )}
        {report.validation_notes.length > 0 && (
          <Notice tone="warn">
            <ul className="space-y-1">
              {report.validation_notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </Notice>
        )}
        {citations.length > 0 && (
          <section ref={sources}>
            <h3 className="mb-2 font-semibold">Sources</h3>
            <div className="space-y-2">
              {citations.map((citation) => (
                <SourceCard
                  key={citation.marker}
                  citation={citation}
                  open={open === citation.marker}
                  onToggle={() => setOpen(open === citation.marker ? null : citation.marker)}
                />
              ))}
            </div>
          </section>
        )}
        <details className="text-sm">
          <summary className="text-muted">What you entered</summary>
          <p className="mt-2 whitespace-pre-wrap">{incident.request.description}</p>
          {incident.request.affected_services.length > 0 && (
            <p className="mt-2 text-muted">
              Affected: {incident.request.affected_services.join(", ")}
            </p>
          )}
          {incident.request.logs && (
            <pre className="mt-2 max-h-72 overflow-auto rounded-md bg-sunken p-3 text-xs">
              {incident.request.logs}
            </pre>
          )}
        </details>
      </div>
    </Panel>
  );
}

/** Shows `commands` as code. The report is plain text otherwise. */
function WithCode({ text }: { text: string }) {
  return text.split(/`([^`]+)`/).map((part, index) =>
    index % 2 ? (
      <code key={index} className="rounded bg-sunken px-1 py-0.5 font-mono text-[0.85em]">
        {part}
      </code>
    ) : (
      part
    ),
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-1.5 font-semibold">{title}</h3>
      {children}
    </section>
  );
}
