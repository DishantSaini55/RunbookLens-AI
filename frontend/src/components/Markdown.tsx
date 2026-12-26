import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { linkCitations } from "../utils/format";

interface Props {
  text: string;
  citations?: readonly number[];
  onCite?: (marker: number) => void;
}

/**
 * Model output is untrusted. react-markdown never renders raw HTML, images are blocked because
 * loading one would contact a foreign server, and links are shown as plain text.
 */
export const Markdown = memo(function Markdown({ text, citations = [], onCite }: Props) {
  return (
    <div className="prose-answer min-w-0 [overflow-wrap:anywhere]">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        disallowedElements={["img"]}
        components={{
          a: ({ href, children }) => {
            const marker = href?.match(/^#cite-(\d+)$/)?.[1];
            if (!marker) return <span>{children}</span>;
            return <CiteButton marker={Number(marker)} onCite={onCite} />;
          },
        }}
      >
        {linkCitations(text, new Set(citations))}
      </ReactMarkdown>
    </div>
  );
});

export function CiteButton({
  marker,
  onCite,
}: {
  marker: number;
  onCite?: (marker: number) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onCite?.(marker)}
      aria-label={`Show source ${marker}`}
      className="mx-0.5 inline-flex min-w-5 items-center justify-center rounded bg-accent-soft px-1 align-[0.1em] text-xs font-semibold text-accent hover:bg-accent hover:text-accent-ink"
    >
      {marker}
    </button>
  );
}
