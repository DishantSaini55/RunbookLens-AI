import type { Job } from "../types/api";
import { humanize } from "../utils/format";
import { Badge, ProgressBar } from "./ui";

export const isActive = (job: { status: string }) =>
  job.status === "queued" || job.status === "running";

export function JobRow({ job }: { job: Job }) {
  return (
    <li className="py-2.5 text-sm">
      <div className="flex items-start justify-between gap-3">
        <span className="min-w-0 [overflow-wrap:anywhere]">{job.document_name}</span>
        {job.status === "completed" ? (
          <Badge tone="good">{job.kind === "reindex" ? "Reindexed" : "Indexed"}</Badge>
        ) : job.status === "failed" ? (
          <Badge tone="bad">Failed</Badge>
        ) : (
          <Badge tone="accent">{humanize(job.stage || job.status)}</Badge>
        )}
      </div>
      {isActive(job) && (
        <div className="mt-2">
          <ProgressBar value={job.progress} label={`Progress of ${job.document_name}`} />
        </div>
      )}
      <p className="mt-0.5 text-xs text-muted [overflow-wrap:anywhere]">
        {job.error ??
          (job.status === "completed" &&
            `${job.embedded_chunks} chunks embedded, ${job.reused_chunks} reused`)}
      </p>
    </li>
  );
}
