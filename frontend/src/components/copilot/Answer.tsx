import { Check, Copy, PanelRight, ThumbsDown, ThumbsUp } from "lucide-react";
import { useState } from "react";
import { api } from "../../services/api";
import type { Message } from "../../types/api";
import { formatDuration } from "../../utils/format";
import { Markdown } from "../Markdown";
import { Badge, Button, cx, Notice } from "../ui";

const STATUS = {
  answered: null,
  insufficient_evidence: { tone: "warn", label: "Not enough evidence" },
  out_of_scope: { tone: "neutral", label: "Outside the documents" },
  error: { tone: "bad", label: "Failed" },
} as const;

export function Answer({
  message,
  selected,
  onInspect,
  onRetry,
  onFeedback,
}: {
  message: Message;
  selected: boolean;
  onInspect: (marker: number | null) => void;
  onRetry?: () => void;
  onFeedback: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const status = message.status ? STATUS[message.status] : null;
  const failed = message.status === "error";

  async function copy() {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopyFailed(true);
    }
  }

  return (
    <article aria-label="Answer" className="min-w-0">
      {status && (
        <div className="mb-2">
          <Badge tone={status.tone}>{status.label}</Badge>
        </div>
      )}
      {failed ? (
        <Notice tone="bad">
          {message.content}{" "}
          {onRetry && (
            <button type="button" onClick={onRetry} className="font-medium underline">
              Ask again
            </button>
          )}
        </Notice>
      ) : (
        <Markdown
          text={message.content}
          citations={message.citations.map((citation) => citation.marker)}
          onCite={onInspect}
        />
      )}
      {message.details?.warnings?.map((warning) => (
        <div key={warning} className="mt-3">
          <Notice tone="warn">{warning}</Notice>
        </div>
      ))}
      {!failed && (
        <div className="mt-3 flex flex-wrap items-center gap-1 text-xs text-muted">
          <Button
            variant="ghost"
            icon={copied ? Check : Copy}
            onClick={() => void copy()}
            aria-label={copied ? "Copied" : "Copy answer"}
            title={copied ? "Copied" : "Copy answer"}
          />
          <FeedbackButtons message={message} onSaved={onFeedback} />
          <Button
            variant="ghost"
            icon={PanelRight}
            onClick={() => onInspect(null)}
            aria-pressed={selected}
            className={cx("text-xs", selected && "text-accent")}
          >
            {message.citations.length === 1
              ? "1 source"
              : `${message.citations.length} sources`}
          </Button>
          <span className="ml-1">
            {message.mode === "baseline" ? "Baseline" : "Agentic"} ·{" "}
            {formatDuration(message.details?.latency_ms)}
          </span>
          {copyFailed && <span role="alert">The browser blocked copying.</span>}
        </div>
      )}
    </article>
  );
}

function FeedbackButtons({ message, onSaved }: { message: Message; onSaved: () => void }) {
  const [commenting, setCommenting] = useState(false);
  const [comment, setComment] = useState(message.feedback?.comment ?? "");
  const [error, setError] = useState<string>();
  const rating = message.feedback?.rating;

  async function save(value: "up" | "down", text?: string) {
    setError(undefined);
    try {
      await api.feedback(message.id, value, text?.trim() || undefined);
      setCommenting(value === "down" && text === undefined);
      onSaved();
    } catch (failure) {
      setError((failure as Error).message);
    }
  }

  return (
    <>
      <Button
        variant="ghost"
        icon={ThumbsUp}
        aria-label="Good answer"
        title="Good answer"
        aria-pressed={rating === "up"}
        className={cx(rating === "up" && "bg-good-soft text-good")}
        onClick={() => void save("up")}
      />
      <Button
        variant="ghost"
        icon={ThumbsDown}
        aria-label="Bad answer"
        title="Bad answer"
        aria-pressed={rating === "down"}
        className={cx(rating === "down" && "bg-bad-soft text-bad")}
        onClick={() => void save("down")}
      />
      {error && <span role="alert">{error}</span>}
      {commenting && (
        <form
          className="order-last flex w-full gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void save("down", comment);
          }}
        >
          <input
            autoFocus
            className="control"
            aria-label="What was wrong?"
            placeholder="What was wrong? (optional)"
            maxLength={2000}
            value={comment}
            onChange={(event) => setComment(event.target.value)}
          />
          <Button type="submit">Save</Button>
        </form>
      )}
    </>
  );
}
