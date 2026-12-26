import { RefreshCw, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import {
  Badge,
  Button,
  ConfirmDialog,
  Field,
  LoadError,
  Loading,
  Notice,
  PageHeader,
  Panel,
} from "../components/ui";
import { useResource } from "../hooks/useResource";
import { api } from "../services/api";
import type { Providers, RuntimeSettings, SettingsResponse } from "../types/api";
import { formatNumber } from "../utils/format";

export function SettingsPage() {
  const settings = useResource("settings", api.settings);
  const providers = useResource("providers", api.providers);
  return (
    <>
      <PageHeader
        title="Settings"
        description="API keys and server addresses are set in the server's .env file and are never shown here."
      />
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        {settings.error && !settings.data ? (
          <LoadError error={settings.error} retry={() => void settings.reload()} />
        ) : settings.data ? (
          <SettingsForm
            saved={settings.data}
            providers={providers.data}
            onSaved={() => {
              void settings.reload();
              void providers.reload();
              window.dispatchEvent(new Event("settings-saved")); // the sidebar shows the model
            }}
          />
        ) : (
          <Loading />
        )}
        <Health
          data={providers.data}
          error={providers.error}
          reload={providers.reload}
        />
      </div>
    </>
  );
}

type NumberKey = {
  [K in keyof RuntimeSettings]: RuntimeSettings[K] extends number ? K : never;
}[keyof RuntimeSettings];

interface NumberSetting {
  key: NumberKey;
  label: string;
  hint: string;
  min: number;
  max: number;
  step?: number;
}

const CHUNKING: NumberSetting[] = [
  { key: "chunk_size", label: "Chunk size", hint: "Characters per passage", min: 200, max: 4000 },
  {
    key: "chunk_overlap",
    label: "Chunk overlap",
    hint: "Characters repeated between passages",
    min: 0,
    max: 1000,
  },
];
const RETRIEVAL: NumberSetting[] = [
  { key: "top_k", label: "Top K", hint: "Passages given to the model", min: 1, max: 20 },
  {
    key: "candidate_k",
    label: "Candidates",
    hint: "Passages taken from each search",
    min: 1,
    max: 100,
  },
  {
    key: "max_context_chars",
    label: "Context limit",
    hint: "Characters of source text per answer",
    min: 1000,
    max: 60000,
  },
  {
    key: "max_retries",
    label: "Retries",
    hint: "Extra searches, and extra drafts, per question",
    min: 0,
    max: 4,
  },
];
const RERANKING: NumberSetting[] = [
  { key: "rerank_k", label: "Passages to rerank", hint: "After the merge", min: 1, max: 50 },
  {
    key: "relevance_threshold",
    label: "Minimum relevance",
    hint: "Reranker score, 0 to 1",
    min: 0,
    max: 1,
    step: 0.01,
  },
];
const NUMBERS = [...CHUNKING, ...RETRIEVAL, ...RERANKING].map((item) => item.key);

type Draft = Omit<RuntimeSettings, NumberKey> & Record<NumberKey, string>;

// Numbers are edited as text, so that a field can be empty while someone types.
function toDraft(values: RuntimeSettings): Draft {
  const numbers = Object.fromEntries(NUMBERS.map((key) => [key, String(values[key])]));
  return { ...values, ...(numbers as Record<NumberKey, string>) };
}

function toValues(draft: Draft): RuntimeSettings {
  const numbers = Object.fromEntries(NUMBERS.map((key) => [key, Number(draft[key])]));
  return { ...draft, ...(numbers as Record<NumberKey, number>) };
}

function SettingsForm({
  saved,
  providers,
  onSaved,
}: {
  saved: SettingsResponse;
  providers: Providers | undefined;
  onSaved: () => void;
}) {
  const [draft, setDraft] = useState(() => toDraft(saved.values));
  const [toReindex, setToReindex] = useState(saved.documents_to_reindex);
  const [busy, setBusy] = useState<"save" | "reindex">();
  const [result, setResult] = useState<{ tone: "good" | "bad"; text: string }>();
  const installed = providers?.llm.provider === draft.llm_provider ? providers.llm.installed_models : [];
  const changed = JSON.stringify(toValues(draft)) !== JSON.stringify(saved.values);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy("save");
    setResult(undefined);
    try {
      const next = await api.saveSettings(toValues(draft));
      setDraft(toDraft(next.values));
      setToReindex(next.documents_to_reindex);
      setResult({ tone: "good", text: "Settings saved." });
      onSaved();
    } catch (failure) {
      setResult({ tone: "bad", text: (failure as Error).message });
    } finally {
      setBusy(undefined);
    }
  }

  async function reindexAll() {
    setBusy("reindex");
    setResult(undefined);
    try {
      const { items } = await api.documents({ status: "indexed", limit: 200 });
      const { chunk_size, chunk_overlap } = saved.values;
      const outdated = items.filter(
        (item) =>
          item.chunk_size !== chunk_size ||
          item.chunk_overlap !== chunk_overlap ||
          item.embedding_model !== saved.embedding_model,
      );
      for (const item of outdated) await api.reindex(item.id);
      setToReindex(0);
      setResult({
        tone: "good",
        text: `Reindexing ${outdated.length} documents. Follow it in the knowledge base.`,
      });
      onSaved();
    } catch (failure) {
      setResult({ tone: "bad", text: (failure as Error).message });
    } finally {
      setBusy(undefined);
    }
  }

  const numbers = (items: NumberSetting[]) => (
    <div className="grid gap-4 sm:grid-cols-2">
      {items.map(({ key, label, hint, min, max, step }) => (
        <Field key={key} label={label} hint={`${hint}. ${formatNumber(min)} to ${formatNumber(max)}.`}>
          {(id) => (
            <input
              id={id}
              type="number"
              required
              min={min}
              max={max}
              step={step ?? 1}
              className="control"
              value={draft[key]}
              onChange={(event) => setDraft({ ...draft, [key]: event.target.value })}
            />
          )}
        </Field>
      ))}
    </div>
  );

  return (
    <form onSubmit={(event) => void save(event)} className="min-w-0 space-y-5">
      {toReindex > 0 && (
        <Notice tone="warn">
          {toReindex} documents were indexed with other settings. They stay searchable, but new
          chunk settings apply only after reindexing.{" "}
          <button
            type="button"
            disabled={busy !== undefined}
            onClick={() => void reindexAll()}
            className="font-medium underline disabled:opacity-50"
          >
            {busy === "reindex" ? "Starting" : "Reindex them now"}
          </button>
        </Notice>
      )}
      <Panel title="Language model">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Provider">
            {(id) => (
              <select
                id={id}
                className="control"
                value={draft.llm_provider}
                onChange={(event) =>
                  setDraft({
                    ...draft,
                    llm_provider: event.target.value as RuntimeSettings["llm_provider"],
                  })
                }
              >
                <option value="ollama">Ollama (on this machine)</option>
                <option value="openai">OpenAI API</option>
              </select>
            )}
          </Field>
          <Field
            label="Model"
            hint={
              draft.llm_provider === "openai"
                ? "Questions and retrieved passages are sent to OpenAI."
                : "The model must be pulled in Ollama."
            }
          >
            {(id) => (
              <>
                <input
                  id={id}
                  required
                  list={`${id}-models`}
                  className="control"
                  value={draft.llm_model}
                  onChange={(event) => setDraft({ ...draft, llm_model: event.target.value })}
                />
                <datalist id={`${id}-models`}>
                  {installed.map((name) => (
                    <option key={name} value={name} />
                  ))}
                </datalist>
              </>
            )}
          </Field>
        </div>
      </Panel>
      <Panel title="Chunking">{numbers(CHUNKING)}</Panel>
      <Panel title="Retrieval">{numbers(RETRIEVAL)}</Panel>
      <Panel title="Reranking">
        <label className="mb-4 flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4 accent-accent"
            checked={draft.rerank_enabled}
            onChange={(event) => setDraft({ ...draft, rerank_enabled: event.target.checked })}
          />
          Rerank passages with the cross-encoder in agentic mode
        </label>
        {numbers(RERANKING)}
      </Panel>
      {result && <Notice tone={result.tone}>{result.text}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" busy={busy === "save"} disabled={!changed}>
          Save settings
        </Button>
        <Button
          disabled={busy !== undefined}
          onClick={() => {
            setDraft(toDraft(saved.defaults));
            setResult(undefined);
          }}
        >
          Fill in defaults
        </Button>
      </div>
    </form>
  );
}

function Health({
  data,
  error,
  reload,
}: {
  data: Providers | undefined;
  error: Error | undefined;
  reload: () => Promise<void>;
}) {
  const [checking, setChecking] = useState(false);
  const [target, setTarget] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string>();

  async function check() {
    setChecking(true);
    await reload();
    setChecking(false);
  }

  async function remove() {
    if (!target) return;
    setBusy(true);
    setFailure(undefined);
    try {
      await api.deleteCollection(target);
      setTarget(undefined);
      await reload();
    } catch (reason) {
      setFailure((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel
      title="Provider health"
      actions={
        <Button icon={RefreshCw} busy={checking} onClick={() => void check()}>
          Check
        </Button>
      }
    >
      {error ? (
        <LoadError error={error} retry={() => void check()} />
      ) : !data ? (
        <Loading />
      ) : (
        <dl className="space-y-4 text-sm">
          <Row
            label="Language model"
            name={`${data.llm.provider}/${data.llm.model}`}
            badge={
              data.llm.available ? (
                <Badge tone="good">Ready</Badge>
              ) : (
                <Badge tone="bad">Unavailable</Badge>
              )
            }
            detail={data.llm.available ? undefined : data.llm.detail}
          />
          <Row
            label="Embedding model"
            name={data.embedding_model}
            badge={<Badge>{data.embedding_loaded ? "Loaded" : "Loads on first use"}</Badge>}
          />
          <Row
            label="Reranker"
            name={data.reranker_model}
            badge={<Badge>{data.reranker_loaded ? "Loaded" : "Loads on first use"}</Badge>}
          />
          <div>
            <dt className="text-muted">ChromaDB collections</dt>
            {data.collections.map((collection) => (
              <dd key={collection.name} className="mt-1 flex items-center justify-between gap-2">
                <span className="min-w-0">
                  <span className="block font-mono text-xs break-all">{collection.name}</span>
                  <span className="text-xs text-muted">
                    {formatNumber(collection.vectors)} vectors
                  </span>
                </span>
                {collection.active ? (
                  <Badge tone="good">Active</Badge>
                ) : (
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    aria-label={`Delete collection ${collection.name}`}
                    title="Delete"
                    onClick={() => {
                      setFailure(undefined);
                      setTarget(collection.name);
                    }}
                  />
                )}
              </dd>
            ))}
          </div>
        </dl>
      )}
      {target && (
        <ConfirmDialog
          title="Delete this collection?"
          action="Delete collection"
          busy={busy}
          error={failure}
          onConfirm={() => void remove()}
          onClose={() => setTarget(undefined)}
        >
          {target} belongs to an embedding model that is not in use. Its vectors will be removed
          permanently. Your documents stay.
        </ConfirmDialog>
      )}
    </Panel>
  );
}

function Row({
  label,
  name,
  badge,
  detail,
}: {
  label: string;
  name: string;
  badge: React.ReactNode;
  detail?: string;
}) {
  return (
    <div>
      <dt className="flex items-center justify-between gap-2 text-muted">
        {label} {badge}
      </dt>
      <dd className="mt-0.5 font-mono text-xs break-all">{name}</dd>
      {detail && <dd className="mt-1 text-xs text-bad">{detail}</dd>}
    </div>
  );
}
