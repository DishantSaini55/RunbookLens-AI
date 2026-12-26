"""Draw the README charts from evaluations/reports/latest/summary.csv.

Every bar is a measured value from that file. Run scripts/run_evaluation.py first.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "evaluations" / "reports" / "latest" / "summary.csv"
TARGET = ROOT / "docs" / "images"
COLORS = {"A": "#257de0", "B": "#f47230", "C": "#00b894", "D": "#f2a600"}
INK, MUTED, GRID = "#17211f", "#566460", "#d8dfdc"
BAR, GAP, GROUP_GAP = 24, 2, 56
LEFT, TOP, HEIGHT = 24, 84, 200

Metrics = list[tuple[str, str]]


def percent(value: float) -> str:
    return f"{value * 100:.0f}"


def seconds(value: float) -> str:
    return f"{value / 1000:.1f}"


def draw(
    title: str,
    subtitle: str,
    rows: list[dict[str, str]],
    metrics: Metrics,
    label: Callable[[float], str],
    maximum: float | None = None,
) -> str:
    values = [[float(row[key]) if row[key] else None for row in rows] for key, _ in metrics]
    top = maximum or max(v for group in values for v in group if v is not None)
    group_width = len(rows) * (BAR + GAP) - GAP
    width = max(
        640,  # room for the legend
        LEFT * 2 + len(metrics) * group_width + (len(metrics) - 1) * GROUP_GAP + 24,
        560,
    )
    base = TOP + HEIGHT
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {base + 62}" '
        f'width="{width}" role="img" aria-label="{escape(title)}" '
        'font-family="system-ui, sans-serif">',
        f'<rect width="{width}" height="{base + 62}" rx="8" fill="#ffffff"/>',
        f'<text x="{LEFT}" y="30" font-size="16" font-weight="600" fill="{INK}">{escape(title)}'
        "</text>",
        f'<text x="{LEFT}" y="50" font-size="12" fill="{MUTED}">{escape(subtitle)}</text>',
        f'<line x1="{LEFT}" x2="{width - LEFT}" y1="{base}" y2="{base}" stroke="{GRID}"/>',
    ]
    step = (width - 2 * LEFT) / len(metrics)
    for group, (_, name) in enumerate(metrics):
        center = LEFT + step * (group + 0.5)
        for index, (row, value) in enumerate(zip(rows, values[group], strict=True)):
            x = center - group_width / 2 + index * (BAR + GAP)
            if value is None:
                continue
            height = max(value / top * HEIGHT, 1)
            y, r = base - height, min(4, height)
            parts.append(
                f'<path d="M{x:.1f} {base}V{y + r:.1f}q0 -{r} {r} -{r}h{BAR - 2 * r}'
                f'q{r} 0 {r} {r}V{base}z" fill="{COLORS[row["experiment"]]}"/>'
                f'<text x="{x + BAR / 2:.1f}" y="{y - 5:.1f}" font-size="11" '
                f'text-anchor="middle" fill="{INK}">{label(value)}</text>'
            )
        parts.append(
            f'<text x="{center:.1f}" y="{base + 18}" font-size="12" text-anchor="middle" '
            f'fill="{INK}">{escape(name)}</text>'
        )
    x = LEFT
    for row in rows:
        text = f"{row['experiment']}: {row['label']}"
        parts.append(
            f'<rect x="{x}" y="{base + 36}" width="10" height="10" rx="2" '
            f'fill="{COLORS[row["experiment"]]}"/>'
            f'<text x="{x + 15}" y="{base + 45}" font-size="12" fill="{INK}">{escape(text)}</text>'
        )
        x += 24 + len(text) * 6.3
    return "\n".join([*parts, "</svg>"]) + "\n"


def main() -> None:
    with SOURCE.open(encoding="utf-8", newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if row["questions_used"] == "held_out"]
    count = rows[0]["questions"]
    TARGET.mkdir(parents=True, exist_ok=True)
    charts = {
        "benchmark-retrieval.svg": draw(
            "Retrieval quality",
            f"Percent. {count} held-out questions, answerable ones scored. Higher is better.",
            rows,
            [("recall_at_k", "Recall@5"), ("mrr", "MRR"), ("ndcg_at_k", "NDCG@5")],
            percent,
            1.0,
        ),
        "benchmark-answers.svg": draw(
            "Answer quality",
            f"Percent. {count} held-out questions. Higher is better.",
            rows,
            [
                ("fact_coverage", "Key facts"),
                ("citation_correctness", "Citations"),
                ("abstention_accuracy", "Refusal accuracy"),
                ("correct_refusal_rate", "Refused when it should"),
            ],
            percent,
            1.0,
        ),
        "benchmark-latency.svg": draw(
            "Time per question",
            f"Seconds. {count} held-out questions on one laptop. Lower is better.",
            rows,
            [("average_latency_ms", "Average"), ("p95_latency_ms", "P95")],
            seconds,
        ),
    }
    for name, svg in charts.items():
        (TARGET / name).write_text(svg, encoding="utf-8", newline="\n")
        print(f"docs/images/{name}")


if __name__ == "__main__":
    main()
