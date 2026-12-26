import { FileUp, MessageSquareText, Siren } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ChartPanel } from "../components/charts";
import { isActive, JobRow } from "../components/JobStatus";
import { Empty, LoadError, Loading, PageHeader, Panel } from "../components/ui";
import { useResource } from "../hooks/useResource";
import { api } from "../services/api";
import type { Dashboard, Experiment } from "../types/api";
import { formatDate, formatDuration, formatNumber, formatPercent } from "../utils/format";

export function Overview() {
  const { data, error, reload } = useResource("dashboard", api.dashboard, (value) =>
    value.recent_jobs.some(isActive),
  );
  return (
    <>
      <PageHeader
        title="Overview"
        description="What is indexed, how the copilot is being used, and how fast it answers."
      />
      {error && <LoadError error={error} retry={() => void reload()} />}
      {!data ? !error && <Loading /> : data.totals.documents ? <Content data={data} /> : <Start />}
    </>
  );
}

function Start() {
  return (
    <Panel>
      <Empty title="Add your first runbook">
        <p>
          RunbookLens answers from your own documents. Upload PDF, Word, Markdown, text, CSV or
          Excel files to begin.
        </p>
        <Link
          to="/knowledge"
          className="mt-4 inline-flex items-center gap-2 rounded-md bg-accent px-3 py-2 font-medium text-accent-ink"
        >
          <FileUp className="size-4" aria-hidden /> Add documents
        </Link>
      </Empty>
    </Panel>
  );
}

function Content({ data }: { data: Dashboard }) {
  const { totals, latency, outcomes } = data;
  const used = totals.queries > 0;
  const feedback = totals.feedback_up + totals.feedback_down;
  return (
    <div className="space-y-5">
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-4">
        <Stat label="Indexed documents" value={formatNumber(totals.documents)}>
          {formatNumber(totals.chunks)} chunks
          {totals.failed_documents > 0 && (
            <span className="text-bad"> · {totals.failed_documents} failed</span>
          )}
        </Stat>
        <Stat label="Questions asked" value={formatNumber(totals.queries)}>
          in {formatNumber(totals.conversations)} conversations
        </Stat>
        <Stat label="Average agentic answer" value={formatDuration(latency.agentic.average_ms)}>
          {latency.agentic.count
            ? `P95 ${formatDuration(latency.agentic.p95_ms)}`
            : "No agentic answer yet"}
        </Stat>
        <Stat label="Average baseline answer" value={formatDuration(latency.baseline.average_ms)}>
          {latency.baseline.count
            ? `P95 ${formatDuration(latency.baseline.p95_ms)}`
            : "No baseline answer yet"}
        </Stat>
      </dl>

      <div className="grid gap-5 lg:grid-cols-3">
        <div className="lg:col-span-2">
          {used ? (
            <ChartPanel
              title="Questions per day"
              note="Last 14 days, by answer mode."
              stacked
              format={formatNumber}
              rows={data.daily.map((day) => ({
                label: new Date(`${day.date}T00:00`).toLocaleDateString("en-GB", {
                  day: "numeric",
                  month: "short",
                }),
                agentic: day.agentic,
                baseline: day.baseline,
              }))}
              series={[
                { key: "agentic", label: "Agentic", color: "var(--series-1)" },
                { key: "baseline", label: "Baseline", color: "var(--series-2)" },
              ]}
            />
          ) : (
            <Panel title="Questions per day" className="h-full">
              <Empty title="No questions yet">
                <Link to="/copilot" className="text-accent underline">
                  Ask the copilot
                </Link>
              </Empty>
            </Panel>
          )}
        </div>
        <Panel title="Answers and retrieval">
          <dl className="divide-y divide-line text-sm">
            <Line label="Answered with sources" value={formatNumber(outcomes.answered)} />
            <Line
              label="Not enough evidence"
              value={formatNumber(outcomes.insufficient_evidence)}
            />
            <Line label="Outside the documents" value={formatNumber(outcomes.out_of_scope)} />
            <Line label="Failed" value={formatNumber(outcomes.error)} />
            <Line
              label="Average retrieval, agentic"
              value={formatDuration(latency.agentic.average_retrieval_ms)}
            />
            <Line
              label="Average retrieval, baseline"
              value={formatDuration(latency.baseline.average_retrieval_ms)}
            />
            <Line
              label="Marked as good"
              value={feedback ? `${totals.feedback_up} of ${feedback} rated` : "No ratings yet"}
            />
          </dl>
        </Panel>
      </div>

      <LatestEvaluation data={data} />

      <div className="grid gap-5 lg:grid-cols-3">
        <Panel title="Recent conversations">
          <Links
            empty="No conversations yet."
            items={data.recent_conversations.map((item) => ({
              to: `/copilot/${item.id}`,
              title: item.title,
              date: item.updated_at,
            }))}
            icon={<MessageSquareText className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />}
          />
        </Panel>
        <Panel title="Recent incident reports">
          <Links
            empty="No reports yet."
            items={data.recent_reports.map((item) => ({
              to: `/incidents/${item.id}`,
              title: item.title,
              date: item.created_at,
            }))}
            icon={<Siren className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />}
          />
        </Panel>
        <Panel title="Recent indexing">
          {data.recent_jobs.length ? (
            <ul className="-my-2.5 divide-y divide-line">
              {data.recent_jobs.map((job) => (
                <JobRow key={job.id} job={job} />
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">Nothing has been indexed yet.</p>
          )}
        </Panel>
      </div>
    </div>
  );
}

function LatestEvaluation({ data }: { data: Dashboard }) {
  const run = data.latest_evaluation;
  const rows = run?.summary ? (Object.entries(run.summary) as [Experiment, never][]) : [];
  return (
    <Panel
      title="Latest evaluation"
      actions={
        <Link to="/evaluation" className="text-sm text-accent underline">
          {run ? "See all results" : "Run an evaluation"}
        </Link>
      }
    >
      {!run?.summary ? (
        <p className="text-sm text-muted">No benchmark has been run on this server yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-xl text-sm">
            <thead>
              <tr className="border-b border-line text-left text-muted">
                <th scope="col" className="py-2 pr-3 font-medium">
                  Pipeline
                </th>
                {["Recall", "MRR", "Citations correct", "Refusal accuracy", "Average time"].map(
                  (name) => (
                    <th key={name} scope="col" className="px-2 text-right font-medium">
                      {name}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {rows.map(([key]) => {
                const result = run.summary![key]!;
                return (
                  <tr key={key} className="border-b border-line last:border-0">
                    <th scope="row" className="py-2 pr-3 text-left font-normal">
                      {result.label}
                    </th>
                    <td className="px-2 text-right">{formatPercent(result.recall_at_k)}</td>
                    <td className="px-2 text-right">{result.mrr?.toFixed(3) ?? "–"}</td>
                    <td className="px-2 text-right">
                      {formatPercent(result.citation_correctness)}
                    </td>
                    <td className="px-2 text-right">
                      {formatPercent(result.abstention_accuracy)}
                    </td>
                    <td className="px-2 text-right">
                      {formatDuration(result.average_latency_ms)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-3 text-xs text-muted">
            {run.config.questions} questions, run on {formatDate(run.created_at)} with{" "}
            {run.config.llm}.
          </p>
        </div>
      )}
    </Panel>
  );
}

function Stat({
  label,
  value,
  children,
}: {
  label: string;
  value: string;
  children: ReactNode;
}) {
  return (
    <div className="bg-surface p-4">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tracking-tight">{value}</dd>
      <dd className="mt-0.5 text-xs text-muted">{children}</dd>
    </div>
  );
}

function Line({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3 py-2 first:pt-0 last:pb-0">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right tabular-nums">{value}</dd>
    </div>
  );
}

function Links({
  items,
  icon,
  empty,
}: {
  items: { to: string; title: string; date: string }[];
  icon: ReactNode;
  empty: string;
}) {
  if (!items.length) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <ul className="-mx-2">
      {items.map((item) => (
        <li key={item.to}>
          <Link to={item.to} className="flex gap-2 rounded-md px-2 py-2 text-sm hover:bg-sunken">
            {icon}
            <span className="min-w-0">
              <span className="line-clamp-2 [overflow-wrap:anywhere]">{item.title}</span>
              <span className="text-xs text-muted">{formatDate(item.date)}</span>
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
