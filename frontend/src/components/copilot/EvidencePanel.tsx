import { useEffect, useRef, useState } from "react";
import type { Message } from "../../types/api";
import { formatDuration, humanize } from "../../utils/format";
import { describeDetail, stepLabel } from "../../utils/workflow";
import { place, SourceCard } from "../SourceCard";
import { Badge, cx } from "../ui";

type Tab = "sources" | "retrieved" | "workflow";

/** Shows the evidence behind one answer: cited sources, everything retrieved, and the steps. */
export function EvidencePanel({ message, cited }: { message: Message; cited: number | null }) {
  const [tab, setTab] = useState<Tab>("sources");
  const [open, setOpen] = useState<number | null>(cited);
  const list = useRef<HTMLDivElement>(null);
  const retrieved = message.details?.retrieved ?? [];
  const trace = message.details?.trace ?? [];

  useEffect(() => {
    if (cited === null) return;
    list.current
      ?.querySelector(`[data-marker="${cited}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [cited]);

  const tabs: [Tab, string, number][] = [
    ["sources", "Sources", message.citations.length],
    ["retrieved", "Retrieved", retrieved.length],
    ["workflow", "Workflow", trace.length],
  ];

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div role="tablist" aria-label="Evidence" className="flex gap-1 border-b border-line px-3">
        {tabs.map(([name, label, count]) => (
          <button
            key={name}
            type="button"
            role="tab"
            id={`tab-${name}`}
            aria-selected={tab === name}
            aria-controls="evidence"
            onClick={() => setTab(name)}
            className={cx(
              "-mb-px border-b-2 px-2 py-2.5 text-sm",
              tab === name
                ? "border-accent font-medium"
                : "border-transparent text-muted hover:text-ink",
            )}
          >
            {label} <span className="text-xs text-muted">{count}</span>
          </button>
        ))}
      </div>
      <div
        ref={list}
        id="evidence"
        role="tabpanel"
        aria-labelledby={`tab-${tab}`}
        className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3"
      >
        {tab === "sources" &&
          (message.citations.length ? (
            message.citations.map((citation) => (
              <SourceCard
                key={citation.marker}
                citation={citation}
                open={open === citation.marker}
                onToggle={() => setOpen(open === citation.marker ? null : citation.marker)}
              />
            ))
          ) : (
            <p className="p-2 text-sm text-muted">This answer cites no source.</p>
          ))}

        {tab === "retrieved" &&
          (retrieved.length ? (
            retrieved.map((chunk) => (
              <details key={chunk.id} className="rounded-md border border-line p-3">
                <summary className="text-sm">
                  <span className="font-medium [overflow-wrap:anywhere]">
                    {chunk.document_name}
                  </span>
                  <span className="block text-xs text-muted">{place(chunk)}</span>
                  <span className="mt-1.5 flex flex-wrap gap-1">
                    <Badge>Vector {chunk.vector_rank ? `#${chunk.vector_rank}` : "–"}</Badge>
                    <Badge>BM25 {chunk.bm25_rank ? `#${chunk.bm25_rank}` : "–"}</Badge>
                    {chunk.rerank_score !== null && (
                      <Badge>Rerank {chunk.rerank_score.toFixed(3)}</Badge>
                    )}
                  </span>
                </summary>
                <p className="mt-2 border-t border-line pt-2 text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">
                  {chunk.text}
                </p>
              </details>
            ))
          ) : (
            <p className="p-2 text-sm text-muted">No passage was retrieved.</p>
          ))}

        {tab === "workflow" && (
          <>
            <dl className="grid grid-cols-2 gap-2 p-1 text-sm">
              <Fact label="Total time" value={formatDuration(message.details?.latency_ms)} />
              <Fact label="Model" value={message.details?.model ?? "–"} />
              {message.details?.category && (
                <Fact label="Question type" value={humanize(message.details.category)} />
              )}
              <Fact label="Retries" value={String(message.details?.retries ?? 0)} />
            </dl>
            <ol className="ml-2 border-l border-line">
              {trace.map((step, index) => (
                <li key={index} className="relative pb-3 pl-4">
                  <span
                    aria-hidden
                    className="absolute top-1.5 -left-[4.5px] size-2 rounded-full bg-accent"
                  />
                  <div className="flex justify-between gap-2 text-sm">
                    <span className="font-medium">{stepLabel(step.node)}</span>
                    <span className="shrink-0 text-muted tabular-nums">
                      {formatDuration(step.duration_ms)}
                    </span>
                  </div>
                  <p className="text-xs text-muted [overflow-wrap:anywhere]">
                    {describeDetail(step.detail)}
                  </p>
                </li>
              ))}
            </ol>
          </>
        )}
      </div>
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="[overflow-wrap:anywhere]">{value}</dd>
    </div>
  );
}
