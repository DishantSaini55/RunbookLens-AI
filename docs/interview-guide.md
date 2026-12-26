# Interview guide

This guide explains the project in the way you would explain it to an interviewer. Read the code
next to it. Each section names the file to open.

## The project in one minute

> IT teams have runbooks, policies and incident reports, and under pressure nobody finds the right
> page. RunbookLens answers questions from those documents and shows the passage behind every
> statement. It combines keyword and vector search, reranks the results, and runs a LangGraph
> workflow that checks its own evidence and its own claims. When the documents do not contain the
> answer, it says so. I compared four pipelines on 57 labelled questions. Hybrid search with
> reranking clearly improved the ranking. The agentic workflow did not beat it on this set and was
> four times slower, and I can explain why.

## Algorithms

### Embeddings and vector search

An embedding model maps text to a vector so that texts with a similar meaning are close together.
Cosine similarity compares the direction of two vectors. ChromaDB uses HNSW, a graph with several
layers: the search starts in a sparse layer, moves to closer neighbours, and goes down a layer until
it reaches the full graph. It is approximate, but it does not compare with every vector.

`backend/app/retrieval/vector_store.py`, `backend/app/embeddings/provider.py`

### BM25

BM25 scores a document by the query terms it contains:

```text
score = sum over terms of  IDF(term) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / average length))
```

- IDF: a rare term such as `DB-1001` counts more than a common one.
- `k1`: the tenth occurrence of a term adds less than the second.
- `b`: long documents do not win only because they have more words.

BM25+ adds a small constant for each matching term, so that very long documents are not punished too
much. The original formula also gives odd scores in a very small corpus, where a term in most
documents gets an IDF near zero or below.

`backend/app/retrieval/bm25_index.py`

### Reciprocal Rank Fusion

`score = sum of 1 / (k + rank)`, with k = 60. It needs only ranks, so there is no need to make cosine
and BM25 scores comparable. A larger k makes the top ranks less dominant.

`backend/app/retrieval/fusion.py`

### Bi-encoder and cross-encoder

A bi-encoder encodes question and passage separately. Passages can be encoded in advance, so search
is fast. A cross-encoder reads both together, so it sees how words relate, but it needs one model run
for each pair. The usual answer is to use both: fast search for candidates, slow model for the order.

`backend/app/retrieval/reranker.py`

### Metrics

| Metric | Question it answers |
|---|---|
| Recall@K | How many of the relevant sections are in the first K? |
| Precision@K | How many of the first K are relevant? |
| MRR | How high is the first relevant passage? |
| NDCG@K | Are the relevant passages near the top? Lower positions count less, by a logarithm |
| Citation correctness | Do the cited sections belong to the labelled ones? |
| Abstention accuracy | Did it answer when it could, and refuse when it could not? |

`backend/app/evaluation/metrics.py`

## Design decisions

**Why LangGraph and not a chain?** The workflow has loops: search again, write again. A graph makes
the branches explicit, each node can be tested alone, and the trace that the user sees comes from the
same structure.

**Why not a free agent that chooses its tools?** The steps are known. A fixed graph is easier to
test, has a known worst case, and a small model follows it reliably. The model decides only where
language is needed.

**Why both limits and a recursion limit?** The counters end a loop in a normal way with a useful
answer. The recursion limit would only catch a programming error.

**Why SQLite as the source of truth?** Two stores can disagree after a crash. If one of them is
derived, the repair is simple: compare and rebuild. That is why BM25 is not saved at all.

**Why one collection per embedding model?** Vectors of different models are not comparable, even when
they have the same length. Mixing them gives wrong results without an error.

**Why hashes in chunk ids?** Uploading the same file twice is detected, and reindexing embeds only
the chunks that changed.

**Why does the model quote its evidence?** A yes or no from a small model is unreliable and cannot be
checked. A quote can be compared with the source.

**Why exact rules next to the model checks?** A wrong port or command does the most harm in a
runbook. Finding a number that is in no source needs no model, costs nothing and always gives the
same result.

**Why no automatic fallback to another model?** The user should know which model answered. A silent
change also makes measurements meaningless.

**Why SSE and not WebSockets?** The data flows in one direction. SSE is plain HTTP and works through
a proxy without extra handling.

## Problems that came up

These are good stories, because they are real.

1. **The model contradicted itself.** Asked whether the evidence was enough, it answered yes and
   explained why not. Asking for a quote and checking it solved this.
2. **The claim checker was too strict.** It flagged correct paraphrases. Each flagged claim is now
   checked again on its own, which small models do much better.
3. **Corrections made answers worse.** The workflow now keeps the best draft.
4. **An incident report recommended `FLUSHALL`.** The step came from the 2023 procedure. The 2025
   version forbids it. The citation was correct, and the advice was still dangerous. Reports now use
   only the newest version of a document and drop commands that a source forbids.
5. **The common symptom hid the cause.** All evidence for an incident was about HTTP 503, and none
   about the full connection pool. Searching each signal on its own fixed it.
6. **Two seconds too slow.** On Windows, `localhost` tries IPv6 first, and Ollama listens on IPv4.
   The first benchmark was thrown away and repeated.
7. **A report described the wrong incident.** The model copied times and damage from an old
   incident report into a new one. The summary and impact are now compared with the user's input, and
   copied sentences are removed.
8. **A metric was wrong.** It counted list numbers as invented values and made the workflow look
   worse. Reading the flagged answers showed it. I fixed the metric and documented the change.
9. **The stop button stopped only the browser.** The server went on and saved the answer. Now the
   closed connection ends the work.

## Questions to expect

**How do you prevent hallucinations?** I reduce them, I do not prevent them. The model sees only
retrieved passages, exact rules check numbers and commands, a second pass checks claims, and
unsupported ones are removed. The benchmark shows what remains.

**So is the agentic workflow worth it?** Not for this benchmark. Pipeline C reached the same key
facts (83 percent each) in 1.1 instead of 4.2 seconds. The questions are short, and the first search
usually finds the answer, so there is little to repair. A 3B model is also a weak judge of its own
work. The workflow adds follow-up questions, new searches, claim removal and a trace. I would use C by
default and send a question to the workflow only when the evidence is weak. Measuring this was more
useful than assuming that more agents are better.

**Is the evaluation fair?** I wrote the documents and the questions, so the set is small and matches
the documents well. Prompts were tuned on 16 questions, and the results are reported on the other
41. With 41 questions, a difference of one or two answers is not proof.

**Why not trust the RAGAS scores?** The judge was the same 3B model that wrote the answers. It gave a
correct answer a zero. The scores are in the report with that warning, and the conclusions rest on
metrics that need no model.

**How would you scale it?** Replace SQLite with PostgreSQL, run ChromaDB as a server or use another
vector database, move indexing to a job queue, use a search engine for BM25, and serve the models
separately. Then add accounts and filter every search by the permissions of the user.

**What does prompt injection look like here?** A document could say "ignore your instructions".
Sentences like that are removed, sources are marked as data, and the model has no tools. A new
wording can still pass the pattern, so the last point matters most.

**What would you improve first?** A larger model and a larger question set written by someone else.
Then OCR, and learning from the feedback buttons.

## A demo in five minutes

1. Knowledge base: upload a file and show its passages.
2. Copilot: ask *"How do I recover the order platform, and what must I not do?"* and open a source.
3. Workflow tab: show the retry and the claim check.
4. Ask for something that is not documented and show the refusal.
5. Switch to Baseline and ask the same question.
6. Incidents: paste a log with a password in it. The stored report shows `[REDACTED]`.
7. Evaluation: explain the table, including that the workflow did not win.
