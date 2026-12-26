# RAG pipeline

## Chunking

Parsers return segments: a page of a PDF, a section below a heading, or a group of table rows. The
splitter works inside one segment, so a chunk never mixes two sections, and every citation has an
exact place. The default is 1000 characters with an overlap of 150.

The document name and heading are added to the text that is embedded and indexed. A chunk such as
"Raise it to at most 50" is hard to find without them.

## Two searches

**Dense search.** `BAAI/bge-small-en-v1.5` turns text into vectors, and ChromaDB finds the nearest
ones by cosine distance. This finds passages that say the same thing in other words.

**Keyword search.** BM25+ finds exact terms, which matter for error codes, host names and commands.
The tokenizer keeps `max_connections` as one token and also indexes `max` and `connection`.

## Reciprocal Rank Fusion

Cosine similarity and BM25 scores have different scales and cannot be added. RRF uses the ranks:

```text
score(chunk) = sum over both lists of 1 / (60 + rank in that list)
```

A chunk that is rank 3 in both lists gets 2/63 = 0.0317. A chunk that is rank 1 in only one list gets
1/61 = 0.0164. Agreement between the searches therefore counts more than one good rank.

## Reranking

The two searches compare a question with text that was processed on its own. A cross-encoder,
`cross-encoder/ms-marco-MiniLM-L-6-v2`, reads the question and the passage together. That is more
precise and too slow for the whole corpus, so it only sees the best 15 fused passages.

Passages below a relevance of 0.02 are dropped. The threshold is low on purpose: it removes clear
noise, and the later steps decide whether the evidence is enough.

## ChromaDB

- Each embedding model has its own collection. Vectors of different models cannot be compared.
- Vectors are computed by the application and passed in. ChromaDB does not load a model of its own.
- Metadata holds the document id, name, type, page and section, and is used for filters.
- Deleting a document removes its vectors from all collections, also those of earlier models.
- At startup the store is compared with SQLite, and vectors without a row are deleted.

## The LangGraph workflow

```mermaid
stateDiagram-v2
    [*] --> classify_query
    classify_query --> route_query
    route_query --> retrieve
    route_query --> finalize: outside the documents
    retrieve --> fuse_results
    fuse_results --> rerank
    rerank --> grade_documents
    grade_documents --> assess_evidence
    assess_evidence --> build_context: enough
    assess_evidence --> rewrite_query: not enough, retries left
    assess_evidence --> finalize: nothing new or no retries
    rewrite_query --> retrieve
    build_context --> generate_answer
    generate_answer --> validate_citations
    generate_answer --> rewrite_query: model abstains
    validate_citations --> check_groundedness
    validate_citations --> generate_answer: no citation
    check_groundedness --> evaluate_answer
    check_groundedness --> generate_answer: unsupported claims
    evaluate_answer --> finalize
    evaluate_answer --> rewrite_query: answers something else
    finalize --> [*]
```

| Node | Work | Uses the LLM |
|---|---|---|
| `classify_query` | Makes a follow-up question complete, then picks a category | Yes |
| `route_query` | Chooses a search plan. A question is refused as out of scope only when the index has no good passage either | No |
| `retrieve`, `fuse_results`, `rerank` | The steps above | No |
| `grade_documents` | Applies the threshold and merges evidence from earlier attempts. For comparisons it alternates between documents | No |
| `assess_evidence` | Asks for a supporting quote and checks that the quote is in a source | Yes |
| `rewrite_query` | Writes a new search from what is missing | Yes |
| `build_context` | Numbers the sources, keeps to the size limit and removes instruction-like sentences | No |
| `generate_answer` | Writes the answer from the numbered sources, or abstains | Yes |
| `validate_citations` | Removes markers without a source and adds clear ones that the model forgot | No |
| `check_groundedness` | Checks every claim, as described below | Yes |
| `evaluate_answer` | Checks that the answer responds to the question | Yes |
| `finalize` | Removes unsupported claims, renumbers citations and picks excerpts | No |

Both loops, searching again and writing again, have a limit (default 2). A search that finds nothing
new ends the loop early. LangGraph's recursion limit is a second safeguard.

### Checking claims

1. The answer is split into sentences and list items.
2. Numbers and inline code are compared with the sources by exact rules. A value that no source and
   no question contains is a problem, whatever the model thinks.
3. The model lists the claims that it finds unsupported. Small models list too many, so each one is
   checked again on its own unless most of its words are in the cited source.
4. If problems remain, the answer is written again with that feedback. A second draft that is worse
   than the first is thrown away.
5. Claims that still fail are removed, and the user sees a warning.

### Why the model quotes instead of judging

Asked "is this evidence sufficient?", a 3B model often says yes and gives a reason that says no. A
quote can be checked. If the quote is not in any source, the evidence counts as insufficient.

## Baseline

The baseline searches by vector, puts the top passages into one prompt and calls the model once. It
has the same prompt rules and the same removal of invalid citations, and may also abstain. It does
not use the conversation history. The benchmark uses it with three retrieval methods, so the effect
of retrieval can be seen apart from the effect of the workflow.

## Incident reports

The incident analyzer does not use the graph. It is one structured model call with checks:

1. Secrets are removed from the description and the logs.
2. Log lines are grouped after numbers and ids are masked, so repeated errors are counted together.
3. The description, the services and the most frequent errors are searched one by one. Taking the
   best passage of each in turn keeps a common symptom from pushing out passages about the cause.
4. If two versions of a document are found, such as `recovery-2023` and `recovery-2025`, only the
   newer one is used. Reports of past incidents are never treated as versions.
5. The model fills in a fixed schema and names its sources before it writes each step.
6. A source must support the step that cites it. Otherwise the step is marked as not documented.
7. A step is dropped when it has an invented command or number, a command that a source forbids, or
   when it only tells what happened in a past incident.
8. The summary and the impact are about this incident. A sentence stays only when the user's input
   supports it. A sentence copied from a source is removed.
9. A report without any step is requested once more.
