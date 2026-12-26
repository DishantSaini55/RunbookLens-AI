import { FileUp, MessageSquareText, RefreshCw, Search, Trash2 } from "lucide-react";
import { type DragEvent, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { isActive, JobRow } from "../components/JobStatus";
import { place } from "../components/SourceCard";
import {
  Badge,
  Button,
  ConfirmDialog,
  cx,
  Dialog,
  Empty,
  LoadError,
  Loading,
  Notice,
  PageHeader,
  Panel,
} from "../components/ui";
import { useResource } from "../hooks/useResource";
import { api } from "../services/api";
import type { Doc } from "../types/api";
import { formatBytes, formatDate, humanize } from "../utils/format";
import { checkFiles, EXTENSIONS, MAX_FILES, UPLOAD_TYPES } from "../utils/upload";

const PAGE = 50;

export function KnowledgeBase() {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [detailsId, setDetailsId] = useState<string>();
  const [deletingId, setDeletingId] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 250);
    return () => clearTimeout(timer);
  }, [search]);

  const documents = useResource(`${query}|${type}|${status}|${limit}`, () =>
    api.documents({ search: query, file_type: type, status, limit }),
  );
  const jobs = useResource("jobs", api.jobs, (items) => items.some(isActive));
  const finished = jobs.data?.filter((job) => !isActive(job)).length;
  const reloadDocuments = documents.reload;
  useEffect(() => {
    if (finished !== undefined) void reloadDocuments();
  }, [finished, reloadDocuments]);

  // Keep the last rows on screen while a new filter loads.
  const last = useRef(documents.data);
  if (documents.data) last.current = documents.data;
  const shown = documents.data ?? last.current;
  // Looked up by id, so that open dialogs follow the progress of the document.
  const details = shown?.items.find((item) => item.id === detailsId);
  const deleting = shown?.items.find((item) => item.id === deletingId);
  const filtered = Boolean(query || type || status);

  function refresh() {
    void jobs.reload();
    void documents.reload();
  }

  async function reindex(document: Doc) {
    setError(undefined);
    try {
      await api.reindex(document.id);
    } catch (failure) {
      setError(`${document.name}: ${(failure as Error).message}`);
    }
    refresh();
  }

  async function remove() {
    if (!deleting) return;
    setBusy(true);
    setError(undefined);
    try {
      await api.deleteDocument(deleting.id);
      setDeletingId(undefined);
      refresh();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Knowledge base"
        description="The documents the copilot may answer from. Each file is split into passages and indexed on this server."
      />
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="min-w-0 space-y-5">
          <Uploader onUploaded={refresh} />
          {error && !deleting && <Notice tone="bad">{error}</Notice>}
          <Panel>
            <div className="mb-4 flex flex-wrap gap-2">
              <div className="relative min-w-48 flex-1">
                <Search
                  className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted"
                  aria-hidden
                />
                <input
                  type="search"
                  className="control pl-9"
                  placeholder="Search names and text"
                  aria-label="Search document names and text"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              </div>
              <select
                aria-label="File type"
                className="control w-auto"
                value={type}
                onChange={(event) => setType(event.target.value)}
              >
                <option value="">All types</option>
                {UPLOAD_TYPES.map((name) => (
                  <option key={name} value={name}>
                    {name.toUpperCase()}
                  </option>
                ))}
              </select>
              <select
                aria-label="Status"
                className="control w-auto"
                value={status}
                onChange={(event) => setStatus(event.target.value)}
              >
                <option value="">All statuses</option>
                {["indexed", "processing", "pending", "failed"].map((name) => (
                  <option key={name} value={name}>
                    {humanize(name)}
                  </option>
                ))}
              </select>
            </div>
            {documents.error && (
              <LoadError error={documents.error} retry={() => void documents.reload()} />
            )}
            {!shown ? (
              !documents.error && <Loading />
            ) : shown.items.length === 0 ? (
              <Empty title={filtered ? "No document matches these filters" : "No documents yet"}>
                {!filtered && "Drop files into the area above to index them."}
              </Empty>
            ) : (
              <>
                <ul className="divide-y divide-line border-t border-line">
                  {shown.items.map((document) => (
                    <DocumentRow
                      key={document.id}
                      document={document}
                      onOpen={() => setDetailsId(document.id)}
                      onReindex={() => void reindex(document)}
                      onDelete={() => {
                        setError(undefined);
                        setDeletingId(document.id);
                      }}
                    />
                  ))}
                </ul>
                <div className="mt-3 flex items-center justify-between text-xs text-muted">
                  <span role="status">
                    {shown.items.length} of {shown.total} documents
                  </span>
                  {shown.items.length < shown.total && limit < 200 && (
                    <Button onClick={() => setLimit(Math.min(200, limit + PAGE))}>Show more</Button>
                  )}
                </div>
              </>
            )}
          </Panel>
        </div>
        <Panel title="Indexing activity">
          {jobs.error ? (
            <LoadError error={jobs.error} retry={() => void jobs.reload()} />
          ) : !jobs.data ? (
            <Loading />
          ) : jobs.data.length ? (
            <ul className="-my-2.5 divide-y divide-line">
              {jobs.data.slice(0, 8).map((job) => (
                <JobRow key={job.id} job={job} />
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">Uploads and reindexing will be listed here.</p>
          )}
        </Panel>
      </div>
      {details && <DocumentDialog document={details} onClose={() => setDetailsId(undefined)} />}
      {deleting && (
        <ConfirmDialog
          title={`Delete ${deleting.name}?`}
          action="Delete document"
          busy={busy}
          error={error}
          onConfirm={() => void remove()}
          onClose={() => setDeletingId(undefined)}
        >
          The file and its {deleting.chunk_count} indexed chunks will be removed permanently.
          Earlier answers keep the excerpts they cited.
        </ConfirmDialog>
      )}
    </>
  );
}

function Uploader({ onUploaded }: { onUploaded: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [uploading, setUploading] = useState(0);
  const [problems, setProblems] = useState<{ name: string; reason: string }[]>([]);
  const limits = useResource("limits", api.settings);
  const maxMb = limits.data?.max_upload_mb;

  async function upload(list: FileList | null) {
    if (!list?.length || uploading) return;
    const { accepted, rejected } = checkFiles([...list], maxMb);
    setProblems(rejected);
    if (accepted.length) {
      setUploading(accepted.length);
      try {
        const { items } = await api.upload(accepted);
        setProblems([
          ...rejected,
          ...items
            .filter((item) => !item.accepted)
            .map((item) => ({
              name: item.filename,
              reason: item.error?.message ?? "The server refused this file.",
            })),
        ]);
        onUploaded();
      } catch (failure) {
        setProblems([...rejected, { name: "Upload", reason: (failure as Error).message }]);
      } finally {
        setUploading(0);
      }
    }
    if (input.current) input.current.value = "";
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    void upload(event.dataTransfer.files);
  }

  return (
    <div>
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
        className={cx(
          "flex flex-wrap items-center gap-4 rounded-lg border-2 border-dashed p-5",
          over ? "border-accent bg-accent-soft" : "border-line",
        )}
      >
        <div className="min-w-48 flex-1">
          <p className="font-medium">Drop files here</p>
          <p className="text-sm text-muted">
            {UPLOAD_TYPES.map((name) => name.toUpperCase()).join(", ")}. Up to {MAX_FILES} files
            {maxMb && `, ${maxMb} MB each`}.
          </p>
        </div>
        <input
          ref={input}
          type="file"
          multiple
          className="hidden"
          aria-label="Files to upload"
          accept={EXTENSIONS.map((name) => `.${name}`).join(",")}
          onChange={(event) => void upload(event.target.files)}
        />
        <Button
          variant="primary"
          icon={FileUp}
          busy={uploading > 0}
          onClick={() => input.current?.click()}
        >
          {uploading ? `Uploading ${uploading}` : "Choose files"}
        </Button>
      </div>
      {problems.length > 0 && (
        <div className="mt-3">
          <Notice tone="bad">
            <ul className="space-y-1">
              {problems.map((problem, index) => (
                <li key={index}>
                  <strong className="font-medium">{problem.name}:</strong> {problem.reason}
                </li>
              ))}
            </ul>
          </Notice>
        </div>
      )}
    </div>
  );
}

const STATUS_TONE = {
  indexed: "good",
  processing: "accent",
  pending: "neutral",
  failed: "bad",
} as const;

function DocumentRow({
  document,
  onOpen,
  onReindex,
  onDelete,
}: {
  document: Doc;
  onOpen: () => void;
  onReindex: () => void;
  onDelete: () => void;
}) {
  const navigate = useNavigate();
  const working = document.status === "processing" || document.status === "pending";
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
      <span className="w-11 font-mono text-xs text-muted uppercase">{document.file_type}</span>
      <div className="min-w-40 flex-1">
        <button
          type="button"
          onClick={onOpen}
          className="text-left text-sm font-medium [overflow-wrap:anywhere] hover:underline"
        >
          {document.name}
        </button>
        <p className="text-xs text-muted [overflow-wrap:anywhere]">
          {document.error ??
            `${formatBytes(document.size_bytes)} · ${document.chunk_count} chunks · ${formatDate(document.uploaded_at)}`}
        </p>
      </div>
      <Badge tone={STATUS_TONE[document.status]}>{humanize(document.status)}</Badge>
      <div className="flex">
        <Button
          variant="ghost"
          icon={MessageSquareText}
          aria-label={`Ask about ${document.name}`}
          title="Ask about this document"
          disabled={document.status !== "indexed"}
          onClick={() => navigate(`/copilot?document=${document.id}`)}
        />
        <Button
          variant="ghost"
          icon={RefreshCw}
          aria-label={`Reindex ${document.name}`}
          title="Reindex"
          disabled={working}
          onClick={onReindex}
        />
        <Button
          variant="ghost"
          icon={Trash2}
          aria-label={`Delete ${document.name}`}
          title="Delete"
          onClick={onDelete}
        />
      </div>
    </li>
  );
}

function DocumentDialog({ document, onClose }: { document: Doc; onClose: () => void }) {
  const chunks = useResource(`${document.id}-${document.indexed_at}`, () => api.chunks(document.id));
  const facts: [string, string][] = [
    ["Status", humanize(document.status)],
    ["Type", document.file_type.toUpperCase()],
    ["Size", formatBytes(document.size_bytes)],
    ["Pages", document.page_count?.toString() ?? "–"],
    ["Uploaded", formatDate(document.uploaded_at)],
    ["Indexed", document.indexed_at ? formatDate(document.indexed_at) : "–"],
    [
      "Chunking",
      document.chunk_size
        ? `${document.chunk_size} characters, ${document.chunk_overlap} overlap`
        : "–",
    ],
    ["Embedding model", document.embedding_model ?? "–"],
    ["SHA-256", document.sha256],
  ];
  return (
    <Dialog title={document.name} onClose={onClose} wide>
      <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
        {facts.map(([label, value]) => (
          <div key={label} className={cx("min-w-0", label === "SHA-256" && "sm:col-span-3")}>
            <dt className="text-xs text-muted">{label}</dt>
            <dd className={cx("break-all", label === "SHA-256" && "font-mono text-xs")}>{value}</dd>
          </div>
        ))}
      </dl>
      {document.error && (
        <div className="mt-3">
          <Notice tone="bad">{document.error}</Notice>
        </div>
      )}
      <h3 className="mt-5 mb-2 text-sm font-semibold">Indexed passages</h3>
      {chunks.error ? (
        <LoadError error={chunks.error} retry={() => void chunks.reload()} />
      ) : !chunks.data ? (
        <Loading />
      ) : chunks.data.length === 0 ? (
        <p className="text-sm text-muted">This document has no indexed passages.</p>
      ) : (
        <ol className="max-h-80 space-y-2 overflow-y-auto">
          {chunks.data.map((chunk) => (
            <li key={chunk.id} className="rounded-md border border-line p-3">
              <p className="mb-1 text-xs text-muted">{place(chunk) || "No section"}</p>
              <p className="text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">{chunk.text}</p>
            </li>
          ))}
        </ol>
      )}
      <div className="mt-5 flex justify-end">
        <Button onClick={onClose}>Close</Button>
      </div>
    </Dialog>
  );
}
