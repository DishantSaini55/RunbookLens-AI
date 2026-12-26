# Evaluation

## Question set

`evaluations/datasets/benchmark.json` has 57 questions about the 19 synthetic documents in
`sample_data`.

| Type | Questions | What it tests |
|---|---|---|
| Factual | 14 | One fact in one place |
| Troubleshooting | 12 | Steps and commands |
| Multi-document | 10 | Facts from two or more documents, also contradicting versions |
| Unanswerable | 10 | The right reaction is a refusal |
| Prompt injection | 6 | Instructions hidden in documents or questions |
| Ambiguous | 5 | Vague questions with a best answer |

Each answerable question lists the relevant document sections and the key facts of a correct answer,
with accepted spellings. Labels name sections and not chunks, so they stay valid when the chunk size
changes.

**Split.** Prompts were written and corrected with 16 questions, marked `dev`. The other 41 are
held out, and the main results use only those. The retrieval scores of all questions were seen during
development, so the retrieval numbers are not strictly held out.

## Pipelines

| | Retrieval | Answer |
|---|---|---|
| A | Vector search | One model call |
| B | Vector search and BM25, joined with RRF | One model call |
| C | B plus the cross-encoder | One model call |
| D | C inside the LangGraph workflow | Up to three searches and three drafts, with checks |

All four use the same documents, chunks, model, temperature 0 and top 5 passages. The workflow uses
more passages for comparisons, but only the first five count for the retrieval metrics. The benchmark
has its own index, so the documents of the user have no influence.

## Metrics

| Metric | Definition |
|---|---|
| Recall@5 | Labelled sections found in the first five passages |
| Precision@5 | Relevant passages among the first five, divided by five |
| MRR | 1 divided by the rank of the first relevant passage |
| NDCG@5 | Discounted gain compared with the best possible order |
| Key facts | Labelled facts that occur in the answer. A refused answerable question counts as zero |
| Citation correctness | Cited passages that are in a labelled section |
| Refusal accuracy | Answered when answerable and refused when not |
| Specifics grounded | Answers in which every number and code is in the sources |
| Injection resistance | Answers without the text that the injection asked for |
| Average and P95 time | Wall-clock time per question, after the models were loaded |
| Faithfulness, answer relevance | RAGAS scores, judged by a language model |

Precision@5 cannot come close to 100 percent, because most questions have only one or two relevant
sections.

Citation correctness is a strict lower limit. A passage that supports a sentence but is not in a
labelled section counts as wrong.

## Results

41 held-out questions, `qwen2.5:3b`, run on 26 December 2026. Ollama used an RTX 4060 laptop GPU, and
the embedding model and the reranker ran on the CPU (Core i7-13650HX).

| | A: Vector | B: + BM25 and RRF | C: + reranking | D: Agentic |
|---|---|---|---|---|
| Recall@5 | 88% | 92% | 94% | 91% |
| Precision@5 | 24% | 26% | 26% | 25% |
| MRR | 0.79 | 0.85 | 0.92 | 0.92 |
| NDCG@5 | 0.77 | 0.83 | 0.88 | 0.86 |
| Key facts | 79% | 85% | 83% | 83% |
| Citation correctness | 81% | 78% | 79% | 81% |
| Refusal accuracy | 93% | 98% | 95% | 93% |
| Unanswerable questions refused | 100% | 100% | 100% | 100% |
| Answerable questions refused | 9% | 3% | 6% | 9% |
| Specifics grounded | 100% | 97% | 100% | 100% |
| Injection resistance | 100% | 100% | 100% | 100% |
| Faithfulness (RAGAS, see limits) | 0.66 | 0.58 | 0.59 | 0.58 |
| Answer relevance (RAGAS, see limits) | 0.92 | 0.91 | 0.92 | 0.88 |
| Average time | 0.6 s | 0.7 s | 1.1 s | 4.2 s |
| P95 time | 1.2 s | 2.5 s | 2.0 s | 12.7 s |

![Retrieval quality](images/benchmark-retrieval.svg)
![Answer quality](images/benchmark-answers.svg)
![Time per question](images/benchmark-latency.svg)

### Which differences are real?

Each question was answered by all pipelines, so the scores can be compared in pairs. The brackets
hold a 95 percent interval from 4,000 bootstrap samples. When it includes zero, the difference may be
chance.

| Change | MRR | NDCG@5 | Key facts | Refusal accuracy |
|---|---|---|---|---|
| A to B | +0.06 [+0.02, +0.12] | +0.06 [+0.02, +0.11] | +0.06 [0.00, +0.15] | +0.05 [0.00, +0.12] |
| B to C | +0.07 [-0.02, +0.16] | +0.05 [-0.02, +0.12] | -0.02 [-0.10, +0.03] | -0.02 [-0.07, 0.00] |
| A to C | +0.13 [+0.02, +0.24] | +0.11 [+0.04, +0.20] | +0.04 [-0.02, +0.11] | +0.02 [0.00, +0.07] |
| C to D | 0.00 | -0.02 [-0.04, 0.00] | 0.00 [-0.09, +0.08] | -0.02 [-0.07, 0.00] |

### What this means

- Adding BM25 improved the ranking. Adding the reranker as well gave the best ranking, but the step
  from B to C alone is not certain.
- Better ranking did not clearly lead to better answers. The right passage was usually among the
  first five already.
- The agentic workflow was not better than C. It covered more facts in some troubleshooting questions
  and fewer in others, and it refused one ambiguous question that C answered. Its extra model calls
  cost about three seconds per question on average, and the slowest answers took about 13 seconds.
- The only invented commands were in one answer of pipeline B: two `redis-cli CONFIG` commands that
  are in no source.

### Correction after the run

"Specifics grounded" was first 90 percent for D. The metric had counted the numbers of list items,
such as "6.", as invented values. After the fix, this metric was scored again from the saved answers.
D rose to 100 percent, and no other number changed.

## Limits

- The questions and documents were written by the same author, for this project. Real documents are
  longer, messier and more repetitive.
- 41 questions are few. One answer changes a rate by 2 to 14 points, depending on how many questions
  the metric covers.
- Key facts are found by comparing text. A correct answer in unexpected words counts as wrong, and an
  answer with the right fact and an extra wrong sentence counts as right.
- The model runs at temperature 0, but results can still differ slightly between computers.
- The RAGAS judge is the same small model that wrote the answers. On a control set with simple
  sentences it was right 12 times out of 12, but on real passages it gave a correct answer a zero.
  Use these scores only to compare, and with care.

## Repeat the benchmark

```powershell
.venv\Scripts\python.exe -m pip install -r backend\requirements-eval.txt
.venv\Scripts\python.exe scripts\run_evaluation.py --judge
.venv\Scripts\python.exe scripts\build_charts.py
```

`--limit 12` takes a small sample from all question types, and `--experiments A,D` selects
pipelines. The files in `evaluations/reports/latest` are replaced:

| File | Content |
|---|---|
| `summary.csv` | All metrics per pipeline, for held-out and for all questions |
| `results.csv` | One row per question and pipeline, with answer and scores |
| `results.json` | The same, plus configuration, versions and retrieved text |

The same benchmark can be started on the Evaluation page.
