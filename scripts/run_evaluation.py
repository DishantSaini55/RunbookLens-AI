"""Run the benchmark from the command line and store the results.

python scripts/run_evaluation.py                      # all experiments, all questions
python scripts/run_evaluation.py --limit 12           # quick sample
python scripts/run_evaluation.py --judge              # adds the RAGAS metrics
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.services.container import Container  # noqa: E402

COLUMNS = {
    "recall_at_k": "Recall@K",
    "mrr": "MRR",
    "ndcg_at_k": "NDCG@K",
    "fact_coverage": "Facts",
    "citation_correctness": "Citations",
    "abstention_accuracy": "Abstention",
    "average_latency_ms": "Avg ms",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiments", default="A,B,C,D")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--judge", action="store_true", help="also compute the RAGAS metrics")
    parser.add_argument("--output", type=Path, default=ROOT / "evaluations" / "reports" / "latest")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging("WARNING", as_json=False)
    container = Container(settings)
    done = threading.Event()

    def report_progress() -> None:
        last = None
        while not done.wait(5):
            run = container.evaluation.list(1)
            if run and (run[0].progress, run[0].stage) != last:
                last = (run[0].progress, run[0].stage)
                print(f"{last[0]:3d}%  {last[1]}", flush=True)

    threading.Thread(target=report_progress, daemon=True).start()
    started = time.time()
    try:
        run = container.evaluation.start(
            experiments=args.experiments.split(","),
            question_limit=args.limit,
            use_judge=args.judge,
            output_dir=args.output.resolve(),
        )
        while run.status in ("queued", "running"):
            time.sleep(1)
            run = container.evaluation.get(run.id)
    except AppError as error:
        print(f"Error: {error.message}", file=sys.stderr)
        return 1
    finally:
        done.set()
        container.close()
    if run.status != "completed":
        print(f"The run failed: {run.error}", file=sys.stderr)
        return 1

    print(f"\nFinished in {time.time() - started:.0f} s. Held-out questions only:\n")
    print(f"{'Experiment':<24}" + "".join(f"{title:>12}" for title in COLUMNS.values()))
    for summary in run.summary.values():
        cells = [summary["held_out"][name] for name in COLUMNS]
        print(
            f"{summary['label']:<24}"
            + "".join(f"{'-' if v is None else format(v, '.3g'):>12}" for v in cells)
        )
    print(f"\nResults: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
