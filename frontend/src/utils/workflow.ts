import { formatPercent, humanize } from "./format";

const RUNNING: Record<string, string> = {
  classify_query: "Reading the question",
  route_query: "Choosing a path",
  retrieve: "Searching the documents",
  fuse_results: "Merging search results",
  rerank: "Reranking passages",
  grade_documents: "Grading passages",
  assess_evidence: "Checking the evidence",
  rewrite_query: "Rewriting the search",
  build_context: "Preparing the sources",
  generate_answer: "Writing the answer",
  validate_citations: "Checking citations",
  check_groundedness: "Checking claims against sources",
  evaluate_answer: "Reviewing the answer",
  finalize: "Finishing",
};

export const stepLabel = (node: string) => RUNNING[node] ?? humanize(node);

/** One line that says what a workflow step decided, built from its recorded detail. */
export function describeDetail(detail: Record<string, unknown>): string {
  return Object.entries(detail)
    .map(([key, value]) => {
      if (value === null || value === undefined || value === "") return null;
      if (Array.isArray(value)) {
        if (value.length === 0) return null;
        const simple = value.every((item) => typeof item !== "object");
        return `${humanize(key)}: ${simple ? value.join(", ") : value.length}`;
      }
      if (typeof value === "object") {
        const inner = Object.entries(value)
          .map(([name, item]) => `${name} ${String(item)}`)
          .join(", ");
        return inner && `${humanize(key)}: ${inner}`;
      }
      if (typeof value === "boolean") return `${humanize(key)}: ${value ? "yes" : "no"}`;
      if (typeof value === "number" && !Number.isInteger(value)) {
        return `${humanize(key)}: ${value <= 1 ? formatPercent(value) : value.toFixed(1)}`;
      }
      return `${humanize(key)}: ${String(value)}`;
    })
    .filter(Boolean)
    .join(" · ");
}
