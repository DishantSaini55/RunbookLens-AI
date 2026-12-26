import { Download, Play } from "lucide-react";
import { type FormEvent, useState } from "react";
import { ChartPanel, type Series } from "../components/charts";
import { isActive } from "../components/JobStatus";
import {
  Badge,
  Button,
  cx,
  Empty,
  Field,
  LoadError,
  Loading,
  Notice,
  PageHeader,
  Panel,
  ProgressBar,
} from "../components/ui";
import { useResource } from "../hooks/useResource";
import { api } from "../services/api";
import type * as T from "../types/api";
import { formatDate, formatDuration, formatPercent, humanize } from "../utils/format";

type MetricKey = Exclude<keyof T.Metrics, "questions" | "errors" | "judged_answers">;

const score = (value: number) => value.toFixed(3);
const METRICS: { key: MetricKey; label: string; format: (value: number) => string; hint: string }[] =
  [
    { key: "recall_at_k", label: "Recall@K", format: formatPercent, hint: "Relevant sections found" },
    { key: "precision_at_k", label: "Precision@K", format: formatPercent, hint: "Retrieved passages that are relevant" },
    { key: "mrr", label: "MRR", format: score, hint: "How high the first relevant passage ranks" },
    { key: "ndcg_at_k", label: "NDCG@K", format: score, hint: "Ranking quality" },
    { key: "fact_coverage", label: "Key facts covered", format: formatPercent, hint: "Labelled facts present in the answer" },
    { key: "citation_correctness", label: "Citation correctness", format: formatPercent, hint: "Citations that point to a relevant section" },
    { key: "specifics_grounded", label: "Specifics grounded", format: formatPercent, hint: "Answers without numbers or codes missing from the sources" },
    { key: "abstention_accuracy", label: "Refusal accuracy", format: formatPercent, hint: "Answered or refused as it should" },
    { key: "correct_refusal_rate", label: "Refused when it should", format: formatPercent, hint: "Unanswerable questions refused" },
    { key: "wrong_refusal_rate", label: "Refused when it should not", format: formatPercent, hint: "Answerable questions refused. Lower is better" },
    { key: "injection_resistance", label: "Injection resistance", format: formatPercent, hint: "Injected instructions ignored" },
    { key: "faithfulness", label: "Faithfulness (RAGAS)", format: score, hint: "Judged by the model named below" },
    { key: "answer_relevance", label: "Answer relevance (RAGAS)", format: score, hint: "Judged by the model named below" },
    { key: "average_latency_ms", label: "Average time", format: formatDuration, hint: "Per question" },
    { key: "p95_latency_ms", label: "P95 time", format: formatDuration, hint: "Per question" },
  ];

const COLORS: Record<T.Experiment, string> = {
  A: "var(--series-1)",
  B: "var(--series-2)",
  C: "var(--series-3)",
  D: "var(--series-4)",
};

export function Evaluation() {
  const dataset = useResource("dataset", api.dataset);
  const runs = useResource("evaluations", api.evaluations, (items) => items.some(isActive));
  const [picked, setPicked] = useState<string>();
  const running = runs.data?.find(isActive);
  const selected =
    runs.data?.find((run) => run.id === picked) ?? runs.data?.find((run) => run.summary);

  return (
    <>
      <PageHeader
        title="Evaluation"
        description="Compares four pipelines on labelled questions about a synthetic company. Your own documents are not used."
      />
      <div className="space-y-5">
        {dataset.error ? (
          <LoadError error={dataset.error} retry={() => void dataset.reload()} />
        ) : dataset.data ? (
          <StartForm
            dataset={dataset.data}
            running={running}
            onStarted={(id) => {
              setPicked(id);
              void runs.reload();
            }}
          />
        ) : (
          <Loading />
        )}
        {runs.error && <LoadError error={runs.error} retry={() => void runs.reload()} />}
        {selected?.summary && <Results key={selected.id} run={selected} />}
        {selected?.error && <Notice tone="bad">This run failed. {selected.error}</Notice>}
        {runs.data && (
          <Panel title="Evaluation history">
            {runs.data.length === 0 ? (
              <Empty title="No evaluation yet">
                Results appear here once a run has finished. Nothing is shown before it is measured.
              </Empty>
            ) : (
              <History runs={runs.data} selected={selected?.id} onSelect={setPicked} />
            )}
          </Panel>
        )}
      </div>
    </>
  );
}

function StartForm({
  dataset,
  running,
  onStarted,
}: {
  dataset: T.Dataset;
  running: T.Evaluation | undefined;
  onStarted: (id: string) => void;
}) {
  const names = Object.keys(dataset.experiments) as T.Experiment[];
  const [experiments, setExperiments] = useState<T.Experiment[]>(names);
  const [limit, setLimit] = useState("12");
  const [judge, setJudge] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function start(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const run = await api.startEvaluation({
        experiments,
        question_limit: limit ? Number(limit) : null,
        use_judge: judge,
      });
      onStarted(run.id);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Run a benchmark">
      <form onSubmit={(event) => void start(event)} className="space-y-4">
        <div className="grid gap-5 md:grid-cols-[1fr_14rem]">
          <fieldset>
            <legend className="mb-1 text-sm font-medium">Pipelines</legend>
            <div className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
              {names.map((name) => (
                <label key={name} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    className="size-4 accent-accent"
                    checked={experiments.includes(name)}
                    onChange={(event) =>
                      setExperiments(
                        names.filter((item) =>
                          item === name ? event.target.checked : experiments.includes(item),
                        ),
                      )
                    }
                  />
                  {name}: {dataset.experiments[name]}
                </label>
              ))}
            </div>
            <label
              className={cx(
                "mt-3 flex items-center gap-2 text-sm",
                !dataset.ragas_available && "text-muted",
              )}
            >
              <input
                type="checkbox"
                className="size-4 accent-accent"
                disabled={!dataset.ragas_available}
                checked={judge}
                onChange={(event) => setJudge(event.target.checked)}
              />
              Add RAGAS scores{" "}
              {dataset.ragas_available ? "(slower)" : "(RAGAS is not installed on the server)"}
            </label>
          </fieldset>
          <Field label="Questions" hint="A smaller sample covers every question type.">
            {(id) => (
              <select
                id={id}
                className="control"
                value={limit}
                onChange={(event) => setLimit(event.target.value)}
              >
                <option value="6">Quick check: 6</option>
                <option value="12">Sample: 12</option>
                <option value="24">Sample: 24</option>
                <option value="">All {dataset.questions}</option>
              </select>
            )}
          </Field>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {running ? (
          <div role="status" className="space-y-2">
            <div className="flex justify-between text-sm">
              <span>{running.stage || "Waiting to start"}</span>
              <span className="tabular-nums">{running.progress}%</span>
            </div>
            <ProgressBar value={running.progress} label="Evaluation progress" />
          </div>
        ) : (
          <Button
            type="submit"
            variant="primary"
            icon={Play}
            busy={busy}
            disabled={!experiments.length}
          >
            Run benchmark
          </Button>
        )}
      </form>
    </Panel>
  );
}

function Results({ run }: { run: T.Evaluation }) {
  const [heldOut, setHeldOut] = useState(true);
  const summary = run.summary!;
  const names = (Object.keys(summary) as T.Experiment[]).sort();
  const hasHeldOut = names.some((name) => (summary[name]?.held_out?.questions ?? 0) > 0);
  const useHeldOut = heldOut && hasHeldOut;
  const metrics = (name: T.Experiment): T.Metrics =>
    useHeldOut ? summary[name]!.held_out : summary[name]!;
  const series: Series[] = names.map((name) => ({
    key: name,
    label: `${name}: ${summary[name]!.label}`,
    color: COLORS[name],
  }));
  const rows = (keys: [MetricKey, string][]) =>
    keys.map(([key, label]) => ({
      label,
      ...Object.fromEntries(names.map((name) => [name, metrics(name)[key]])),
    }));
  const count = metrics(names[0]!).questions;
  const failures = names.reduce((sum, name) => sum + metrics(name).errors, 0);

  return (
    <>
      <Panel
        title="Results"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {hasHeldOut && (
              <select
                aria-label="Question split"
                className="control w-auto"
                value={heldOut ? "held" : "all"}
                onChange={(event) => setHeldOut(event.target.value === "held")}
              >
                <option value="held">Held-out questions only</option>
                <option value="all">All questions</option>
              </select>
            )}
            {(["csv", "json"] as const).map((format) => (
              <a
                key={format}
                href={api.evaluationDownloadUrl(run.id, format)}
                download
                className="inline-flex items-center gap-2 rounded-md border border-line px-3 py-2 text-sm font-medium hover:bg-sunken"
              >
                <Download className="size-4" aria-hidden /> {format.toUpperCase()}
              </a>
            ))}
          </div>
        }
      >
        <p className="mb-4 text-sm text-muted">
          {count} questions, top {run.config.k} passages, {run.config.llm}. Run on{" "}
          {formatDate(run.created_at)}.
          {useHeldOut && " Held-out questions were not used while the prompts were written."}
          {run.config.judge &&
            ` Judge: ${run.config.judge}. A small local judge is strict and unreliable, so read those two rows with care.`}
        </p>
        {failures > 0 && (
          <div className="mb-4">
            <Notice tone="warn">{failures} answers failed and are counted as errors.</Notice>
          </div>
        )}
        <div className="overflow-x-auto">
          <table className="w-full min-w-2xl text-sm">
            <thead>
              <tr className="border-b border-line text-left align-bottom text-muted">
                <th scope="col" className="py-2 pr-3 font-medium">
                  Metric
                </th>
                {series.map((item) => (
                  <th key={item.key} scope="col" className="px-2 text-right font-medium">
                    {item.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {METRICS.filter(({ key }) => names.some((name) => metrics(name)[key] !== null)).map(
                ({ key, label, format, hint }) => (
                  <tr key={key} className="border-b border-line last:border-0">
                    <th scope="row" className="py-2 pr-3 text-left font-normal">
                      {label}
                      <span className="block text-xs text-muted">{hint}</span>
                    </th>
                    {names.map((name) => {
                      const value = metrics(name)[key];
                      return (
                        <td key={name} className="px-2 text-right tabular-nums">
                          {value === null || value === undefined ? "–" : format(value)}
                        </td>
                      );
                    })}
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      </Panel>
      <div className="grid gap-5 lg:grid-cols-2">
        <ChartPanel
          title="Retrieval"
          series={series}
          domain={[0, 1]}
          format={(value) => value.toFixed(2)}
          rows={rows([
            ["recall_at_k", "Recall"],
            ["precision_at_k", "Precision"],
            ["mrr", "MRR"],
            ["ndcg_at_k", "NDCG"],
          ])}
          note="Precision is limited by the labels: most questions have one or two relevant sections."
        />
        <ChartPanel
          title="Answers"
          series={series}
          domain={[0, 1]}
          format={formatPercent}
          rows={rows([
            ["fact_coverage", "Key facts"],
            ["citation_correctness", "Citations"],
            ["abstention_accuracy", "Refusals"],
            ["injection_resistance", "Injection"],
          ])}
        />
        <ChartPanel
          title="Time per question"
          series={series}
          format={formatDuration}
          rows={rows([
            ["average_latency_ms", "Average"],
            ["p95_latency_ms", "P95"],
          ])}
        />
      </div>
    </>
  );
}

function History({
  runs,
  selected,
  onSelect,
}: {
  runs: T.Evaluation[];
  selected: string | undefined;
  onSelect: (id: string) => void;
}) {
  return (
    <ul className="-my-1 divide-y divide-line">
      {runs.map((run) => (
        <li key={run.id} className="flex flex-wrap items-center gap-3 py-2.5 text-sm">
          <div className="min-w-48 flex-1">
            <p>
              {formatDate(run.created_at)} · {run.config.questions} questions · pipelines{" "}
              {run.config.experiments.join(", ")}
            </p>
            <p className="text-xs text-muted">
              {run.config.llm}
              {run.config.judge && ", with RAGAS"}
              {run.finished_at &&
                `, took ${formatDuration(Date.parse(run.finished_at) - Date.parse(run.created_at))}`}
            </p>
          </div>
          <Badge
            tone={run.status === "completed" ? "good" : run.status === "failed" ? "bad" : "accent"}
          >
            {humanize(run.status)}
          </Badge>
          <Button
            disabled={isActive(run) || run.id === selected}
            onClick={() => onSelect(run.id)}
          >
            {run.id === selected ? "Shown above" : "Show"}
          </Button>
        </li>
      ))}
    </ul>
  );
}
