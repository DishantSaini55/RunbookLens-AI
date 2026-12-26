import { describe, expect, it } from "vitest";
import { createEventParser } from "../services/api";
import type { StreamEvent } from "../types/api";
import { formatBytes, formatDuration, linkCitations } from "./format";
import { checkFiles, MAX_FILES } from "./upload";
import { describeDetail } from "./workflow";

describe("linkCitations", () => {
  const known = new Set([1, 2]);

  it("links only markers that have a source", () => {
    expect(linkCitations("Restart it [1][2]. Not [3].", known)).toBe(
      "Restart it [1](#cite-1)[2](#cite-2). Not [3].",
    );
  });

  it("leaves code and existing links alone", () => {
    const text = "Use `items[1]` or\n```\nx[2]\n```\nand [1](https://example.com)";
    expect(linkCitations(text, known)).toBe(text);
  });

  it("leaves an unfinished code block alone while an answer streams", () => {
    expect(linkCitations("```\nx[1]", known)).toBe("```\nx[1]");
  });
});

describe("createEventParser", () => {
  it("joins events that were split across network packets", () => {
    const events: StreamEvent[] = [];
    const parse = createEventParser((event) => events.push(event));
    parse('data: {"type":"draft_token","te');
    expect(events).toEqual([]);
    parse('xt":"a"}\n\n: keep-alive\n\ndata: {"type":"draft_token","text":"b"}\n\n');
    expect(events).toEqual([
      { type: "draft_token", text: "a" },
      { type: "draft_token", text: "b" },
    ]);
  });
});

describe("checkFiles", () => {
  it("sorts out unsupported, empty and oversized files", () => {
    const { accepted, rejected } = checkFiles(
      [
        { name: "Guide.PDF", size: 10 },
        { name: "run.exe", size: 10 },
        { name: "empty.txt", size: 0 },
        { name: "huge.csv", size: 3 * 1024 ** 2 },
      ],
      2,
    );
    expect(accepted.map((file) => file.name)).toEqual(["Guide.PDF"]);
    expect(rejected.map((file) => file.name)).toEqual(["run.exe", "empty.txt", "huge.csv"]);
  });

  it("keeps to the number of files the server takes", () => {
    const files = Array.from({ length: MAX_FILES + 1 }, (_, i) => ({ name: `${i}.md`, size: 1 }));
    expect(checkFiles(files).accepted).toHaveLength(MAX_FILES);
  });
});

describe("formatting", () => {
  it("picks a readable unit", () => {
    expect([formatDuration(null), formatDuration(840), formatDuration(2500)]).toEqual([
      "–",
      "840 ms",
      "2.5 s",
    ]);
    expect(formatDuration(65_000)).toBe("1 min 5 s");
    expect(formatBytes(2048)).toBe("2.0 KB");
  });

  it("describes a workflow step without empty values", () => {
    expect(
      describeDetail({ queries: ["a", "b"], reason: null, enough: true, coverage: 0.5, none: [] }),
    ).toBe("Queries: a, b · Enough: yes · Coverage: 50.0%");
  });
});
