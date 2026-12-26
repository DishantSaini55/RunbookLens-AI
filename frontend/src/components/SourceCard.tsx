import { FileText } from "lucide-react";
import type { Citation } from "../types/api";
import { cx } from "./ui";

export function place(source: { section: string | null; page: number | null }): string {
  return [source.section, source.page && `page ${source.page}`].filter(Boolean).join(" · ");
}

export function SourceCard({
  citation,
  open,
  onToggle,
}: {
  citation: Citation;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <article
      data-marker={citation.marker}
      className={cx("rounded-md border bg-surface", open ? "border-accent" : "border-line")}
    >
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-start gap-2 p-3 text-left"
      >
        <span className="mt-px inline-flex min-w-5 justify-center rounded bg-accent-soft px-1 text-xs font-semibold text-accent">
          {citation.marker}
        </span>
        <span className="min-w-0">
          <span className="flex items-center gap-1 text-sm font-medium [overflow-wrap:anywhere]">
            <FileText className="size-3.5 shrink-0 text-muted" aria-hidden />
            {citation.document_name}
          </span>
          <span className="block text-xs text-muted">{place(citation) || "No section"}</span>
        </span>
      </button>
      {open && (
        <div className="border-t border-line p-3">
          <blockquote className="max-h-72 overflow-y-auto text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">
            {citation.excerpt}
          </blockquote>
          <p className="mt-2 font-mono text-[0.6875rem] break-all text-muted">
            {citation.chunk_id}
          </p>
        </div>
      )}
    </article>
  );
}
