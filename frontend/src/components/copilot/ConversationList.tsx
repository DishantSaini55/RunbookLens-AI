import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { NavLink } from "react-router-dom";
import { api } from "../../services/api";
import type { ConversationSummary } from "../../types/api";
import { formatDate } from "../../utils/format";
import { Button, ConfirmDialog, cx, LoadError, Loading } from "../ui";

export function ConversationList({
  items,
  error,
  onRetry,
  onNew,
  onOpen,
  onDeleted,
}: {
  items: ConversationSummary[] | undefined;
  error: Error | undefined;
  onRetry: () => void;
  onNew: () => void;
  onOpen: () => void;
  onDeleted: (id: string) => void;
}) {
  const [target, setTarget] = useState<ConversationSummary>();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string>();

  async function remove() {
    if (!target) return;
    setBusy(true);
    setFailure(undefined);
    try {
      await api.deleteConversation(target.id);
      onDeleted(target.id);
      setTarget(undefined);
    } catch (reason) {
      setFailure((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="p-3">
        <Button icon={Plus} className="w-full" onClick={onNew}>
          New conversation
        </Button>
      </div>
      <nav aria-label="Conversations" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {error ? (
          <LoadError error={error} retry={onRetry} />
        ) : !items ? (
          <Loading />
        ) : items.length === 0 ? (
          <p className="px-2 text-sm text-muted">Your conversations will be listed here.</p>
        ) : (
          items.map((item) => (
            <div key={item.id} className="group relative">
              <NavLink
                to={`/copilot/${item.id}`}
                onClick={onOpen}
                className={({ isActive }) =>
                  cx(
                    "block rounded-md py-2 pr-9 pl-2.5 text-sm",
                    isActive ? "bg-accent-soft" : "hover:bg-sunken",
                  )
                }
              >
                <span className="line-clamp-2 [overflow-wrap:anywhere]">{item.title}</span>
                <span className="text-xs text-muted">{formatDate(item.updated_at)}</span>
              </NavLink>
              <button
                type="button"
                aria-label={`Delete conversation: ${item.title}`}
                title="Delete"
                onClick={() => setTarget(item)}
                className="absolute top-2 right-1.5 rounded p-1.5 text-muted opacity-0 group-hover:opacity-100 hover:text-bad focus-visible:opacity-100 pointer-coarse:opacity-100"
              >
                <Trash2 className="size-3.5" aria-hidden />
              </button>
            </div>
          ))
        )}
      </nav>
      {target && (
        <ConfirmDialog
          title="Delete this conversation?"
          action="Delete conversation"
          busy={busy}
          error={failure}
          onConfirm={() => void remove()}
          onClose={() => setTarget(undefined)}
        >
          “{target.title}” and its {target.message_count} messages will be removed permanently.
        </ConfirmDialog>
      )}
    </>
  );
}
