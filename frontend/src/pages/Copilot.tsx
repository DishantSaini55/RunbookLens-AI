import { ArrowUp, LoaderCircle, MessagesSquare, Square, X } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Answer } from "../components/copilot/Answer";
import { ConversationList } from "../components/copilot/ConversationList";
import { EvidencePanel } from "../components/copilot/EvidencePanel";
import { Markdown } from "../components/Markdown";
import { Button, cx, LoadError, Loading, Notice } from "../components/ui";
import { useResource } from "../hooks/useResource";
import { api } from "../services/api";
import type { Message, Mode, StreamEvent } from "../types/api";
import { stepLabel } from "../utils/workflow";

interface Run {
  question: string;
  conversationId?: string;
  node?: string;
  attempt: number;
  draft: string;
  answer?: Message;
  error?: string;
}

const MODES: { value: Mode; label: string; hint: string }[] = [
  { value: "agentic", label: "Agentic", hint: "Hybrid search, reranking and evidence checks" },
  { value: "baseline", label: "Baseline", hint: "Vector search and one model call" },
];

export function Copilot() {
  const { conversationId } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const documentId = params.get("document");

  const [mode, setMode] = useState<Mode>("agentic");
  const [text, setText] = useState("");
  const [run, setRun] = useState<Run>();
  const [inspected, setInspected] = useState<{ id: string; marker: number | null }>();
  const [drawer, setDrawer] = useState<"conversations" | "evidence">();
  const abort = useRef<AbortController>(null);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const openConversation = useRef(conversationId);
  openConversation.current = conversationId;

  const list = useResource("conversations", api.conversations);
  const conversation = useResource(conversationId ?? null, () => api.conversation(conversationId!));
  const scope = useResource(documentId && `document-${documentId}`, async () => {
    const { items } = await api.documents({ limit: 200 });
    return items.find((item) => item.id === documentId) ?? null;
  });

  const messages = conversation.data?.messages ?? [];
  // The run belongs to the conversation it started in. Its rows disappear once the stored
  // messages have arrived.
  const visibleRun =
    run &&
    run.conversationId === conversationId &&
    !(run.answer && messages.some((message) => message.id === run.answer?.id))
      ? run
      : undefined;
  const busy = run !== undefined && !run.answer && run.error === undefined;
  const answers = [...messages, ...(visibleRun?.answer ? [visibleRun.answer] : [])].filter(
    (message) => message.role === "assistant" && message.status !== "error",
  );
  const shown = answers.find((message) => message.id === inspected?.id) ?? answers.at(-1);

  useEffect(() => () => abort.current?.abort(), []);
  const progress = `${messages.length}-${visibleRun?.node}-${visibleRun?.draft.length}`;
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [progress]);

  async function ask(question: string) {
    const trimmed = question.trim();
    if (!trimmed || busy) return;
    const controller = new AbortController();
    abort.current = controller;
    setText("");
    setInspected(undefined);
    setRun({ question: trimmed, conversationId, attempt: 1, draft: "" });
    let finished = false;

    const onEvent = (event: StreamEvent) => {
      if (event.type === "final") {
        finished = true;
        const id = event.message.conversation_id;
        setRun((old) => old && { ...old, conversationId: id, answer: event.message });
        // Stay where the user is if they opened another conversation in the meantime.
        const stayed = openConversation.current === conversationId;
        if (stayed && id !== conversationId) navigate(`/copilot/${id}`, { replace: true });
        return;
      }
      if (event.type === "error") finished = true;
      setRun((old) => {
        if (!old) return old;
        switch (event.type) {
          case "node_started":
            return { ...old, node: event.node };
          case "draft_started":
            return { ...old, attempt: event.attempt, draft: "" };
          case "draft_token":
            return { ...old, draft: old.draft + event.text };
          case "error":
            return { ...old, error: event.message };
          default:
            return old;
        }
      });
    };

    try {
      await api.ask(
        {
          question: trimmed,
          mode,
          conversation_id: conversationId,
          document_ids: documentId ? [documentId] : [],
        },
        onEvent,
        controller.signal,
      );
      if (!finished) throw new Error("The connection closed before the answer was complete.");
    } catch (failure) {
      const message = controller.signal.aborted
        ? "You stopped this answer."
        : (failure as Error).message;
      setRun((old) => old && { ...old, error: message });
    }
    void list.reload();
    if (conversationId) void conversation.reload();
  }

  // A failed run is stored as a message too, so show only one of the two.
  const storedFailure =
    visibleRun?.error !== undefined && messages.at(-1)?.content === visibleRun.error;
  const questionStored = visibleRun?.error !== undefined && lastQuestion(messages) === visibleRun.question;

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(text);
  }

  function inspect(id: string, marker: number | null) {
    setInspected({ id, marker });
    setDrawer("evidence");
  }

  const empty = !conversationId && !visibleRun;

  return (
    <div className="flex h-full min-w-0">
      <aside
        className={cx(
          "w-60 shrink-0 flex-col border-r border-line bg-surface lg:flex",
          drawer === "conversations" ? "fixed inset-y-0 left-0 z-20 flex w-72 shadow-xl" : "hidden",
        )}
      >
        <DrawerClose label="Close conversations" onClose={() => setDrawer(undefined)} />
        <ConversationList
          items={list.data}
          error={list.error}
          onRetry={() => void list.reload()}
          onOpen={() => setDrawer(undefined)}
          onNew={() => {
            setDrawer(undefined);
            navigate("/copilot");
            input.current?.focus();
          }}
          onDeleted={(id) => {
            void list.reload();
            if (id === conversationId) navigate("/copilot");
          }}
        />
      </aside>

      <section aria-label="Conversation" className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 border-b border-line bg-surface px-4 py-2.5">
          <Button
            variant="ghost"
            icon={MessagesSquare}
            className="lg:hidden"
            aria-label="Show conversations"
            onClick={() => setDrawer("conversations")}
          />
          <h1 className="min-w-0 flex-1 truncate font-semibold">
            {conversation.data?.title ?? (conversationId ? "Conversation" : "New conversation")}
          </h1>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl space-y-6 p-4 md:p-6">
            {conversation.loading && !visibleRun && <Loading label="Loading conversation" />}
            {conversation.error && !visibleRun && (
              <LoadError error={conversation.error} retry={() => void conversation.reload()} />
            )}
            {empty && <Welcome onPick={(question) => void ask(question)} />}
            {messages.map((message, index) =>
              message.role === "user" ? (
                <UserMessage key={message.id} text={message.content} />
              ) : (
                <Answer
                  key={message.id}
                  message={message}
                  selected={shown?.id === message.id}
                  onInspect={(marker) => inspect(message.id, marker)}
                  onFeedback={() => void conversation.reload()}
                  onRetry={
                    index === messages.length - 1 && !busy
                      ? () => void ask(messages[index - 1]?.content ?? "")
                      : undefined
                  }
                />
              ),
            )}
            {visibleRun && (
              <>
                {!questionStored && <UserMessage text={visibleRun.question} />}
                {visibleRun.answer ? (
                  <Answer
                    message={visibleRun.answer}
                    selected={shown?.id === visibleRun.answer.id}
                    onInspect={(marker) => inspect(visibleRun.answer!.id, marker)}
                    onFeedback={() => void conversation.reload()}
                  />
                ) : visibleRun.error !== undefined ? (
                  !storedFailure && (
                    <Notice tone="bad">
                      {visibleRun.error}{" "}
                      <button
                        type="button"
                        className="font-medium underline"
                        onClick={() => void ask(visibleRun.question)}
                      >
                        Ask again
                      </button>
                    </Notice>
                  )
                ) : (
                  <div>
                    <p role="status" className="flex items-center gap-2 text-sm text-muted">
                      <LoaderCircle className="size-4 animate-spin" aria-hidden />
                      {visibleRun.node ? stepLabel(visibleRun.node) : "Sending the question"}
                      {visibleRun.attempt > 1 && " (second attempt)"}
                    </p>
                    {visibleRun.draft && (
                      <div className="mt-3 border-l-2 border-line pl-4">
                        <p className="mb-1 text-xs text-muted">Draft, not checked yet</p>
                        <Markdown text={visibleRun.draft} />
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
            <div ref={end} />
          </div>
        </div>

        <form onSubmit={submit} className="px-4 pb-4 md:px-6">
          <div className="mx-auto max-w-3xl rounded-lg border border-line bg-surface p-2 focus-within:border-accent">
            {documentId && (
              <p className="mb-1 flex items-center gap-1 px-2 text-xs text-muted">
                <span className="truncate">
                  Searching only in{" "}
                  <strong className="font-medium text-ink">
                    {scope.data?.name ?? (scope.loading ? "…" : "a document that was removed")}
                  </strong>
                </span>
                <button
                  type="button"
                  aria-label="Search all documents"
                  title="Search all documents"
                  onClick={() => setParams({})}
                  className="rounded p-1 hover:bg-sunken"
                >
                  <X className="size-3.5" aria-hidden />
                </button>
              </p>
            )}
            <textarea
              ref={input}
              rows={2}
              value={text}
              maxLength={4000}
              aria-label="Your question"
              placeholder="Ask about an error, a procedure or a policy"
              className="block max-h-48 w-full resize-none bg-transparent px-2 py-1 text-[0.9375rem] outline-none [field-sizing:content] placeholder:text-muted"
              onChange={(event) => setText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void ask(text);
                }
              }}
            />
            <div className="flex items-center justify-between gap-2">
              <fieldset className="flex rounded-md bg-sunken p-0.5">
                <legend className="sr-only">Answer mode</legend>
                {MODES.map(({ value, label, hint }) => (
                  <label
                    key={value}
                    title={hint}
                    className={cx(
                      "cursor-pointer rounded px-2.5 py-1 text-xs has-focus-visible:outline-2 has-focus-visible:outline-accent",
                      mode === value ? "bg-surface font-medium" : "text-muted",
                    )}
                  >
                    <input
                      type="radio"
                      name="mode"
                      className="sr-only"
                      checked={mode === value}
                      onChange={() => setMode(value)}
                    />
                    {label}
                  </label>
                ))}
              </fieldset>
              {busy ? (
                <Button
                  icon={Square}
                  aria-label="Stop"
                  title="Stop"
                  onClick={() => abort.current?.abort()}
                />
              ) : (
                <Button
                  type="submit"
                  variant="primary"
                  icon={ArrowUp}
                  aria-label="Send"
                  title="Send"
                  disabled={!text.trim()}
                />
              )}
            </div>
          </div>
        </form>
      </section>

      {shown && (
        <aside
          aria-label="Evidence for the selected answer"
          className={cx(
            "w-80 shrink-0 flex-col border-l border-line bg-surface xl:flex 2xl:w-96",
            drawer === "evidence"
              ? "fixed inset-y-0 right-0 z-20 flex w-[min(24rem,100%)] shadow-xl xl:static xl:w-80 xl:shadow-none"
              : "hidden",
          )}
        >
          <DrawerClose label="Close evidence" wide onClose={() => setDrawer(undefined)} />
          <EvidencePanel
            key={`${shown.id}-${inspected?.id === shown.id ? inspected.marker : ""}`}
            message={shown}
            cited={inspected?.id === shown.id ? inspected.marker : null}
          />
        </aside>
      )}
    </div>
  );
}

function lastQuestion(messages: Message[]) {
  return messages.findLast((message) => message.role === "user")?.content;
}

function DrawerClose({
  label,
  onClose,
  wide,
}: {
  label: string;
  onClose: () => void;
  wide?: boolean;
}) {
  return (
    <div className={cx("flex justify-end p-1", wide ? "xl:hidden" : "lg:hidden")}>
      <Button variant="ghost" icon={X} aria-label={label} onClick={onClose} />
    </div>
  );
}

function UserMessage({ text }: { text: string }) {
  return (
    <div className="ml-auto w-fit max-w-[85%] rounded-lg bg-accent-soft px-4 py-2.5 text-[0.9375rem] whitespace-pre-wrap [overflow-wrap:anywhere]">
      {text}
    </div>
  );
}

/** Suggests questions about documents that are really indexed. */
function Welcome({ onPick }: { onPick: (question: string) => void }) {
  const documents = useResource("welcome", () => api.documents({ status: "indexed", limit: 4 }));
  return (
    <div className="py-10">
      <h2 className="text-xl font-semibold tracking-tight">What do you need to fix?</h2>
      <p className="mt-1 text-sm text-muted">
        Every answer points to the passages it came from. If the documents do not cover your
        question, the copilot says so.
      </p>
      {documents.error && (
        <div className="mt-4">
          <LoadError error={documents.error} retry={() => void documents.reload()} />
        </div>
      )}
      {documents.data?.total === 0 && (
        <p className="mt-6 text-sm">
          There are no documents to search yet.{" "}
          <Link to="/knowledge" className="font-medium text-accent underline">
            Add documents
          </Link>
        </p>
      )}
      <ul className="mt-6 space-y-2">
        {documents.data?.items.map((document) => {
          const question = `What are the key points of ${document.name}?`;
          return (
            <li key={document.id}>
              <button
                type="button"
                onClick={() => onPick(question)}
                className="w-full rounded-md border border-line bg-surface px-3 py-2 text-left text-sm [overflow-wrap:anywhere] hover:border-accent"
              >
                {question}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
