import { useCallback, useEffect, useRef, useState } from "react";

interface Resource<R> {
  data: R | undefined;
  error: Error | undefined;
  loading: boolean;
  reload: () => Promise<void>;
}

/**
 * Loads data for a key and optionally polls while `pollWhile` returns true.
 * Answers that arrive after the key changed are dropped.
 */
export function useResource<R>(
  key: string | null,
  load: () => Promise<R>,
  pollWhile?: (data: R) => boolean,
): Resource<R> {
  const [state, setState] = useState<{ key: string | null; data?: R; error?: Error }>({ key });
  const latest = useRef({ key, load });
  latest.current = { key, load };

  const reload = useCallback(async () => {
    const { key: requested, load: run } = latest.current;
    if (requested === null) return;
    try {
      const data = await run();
      if (latest.current.key === requested) setState({ key: requested, data });
    } catch (error) {
      if (latest.current.key === requested) {
        setState((old) => ({
          key: requested,
          data: old.key === requested ? old.data : undefined,
          error: error as Error,
        }));
      }
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [key, reload]);

  const current = state.key === key ? state : { key };
  const polling = current.data !== undefined && (pollWhile?.(current.data) ?? false);
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(() => void reload(), 1200);
    return () => clearInterval(timer);
  }, [polling, reload]);

  return {
    data: current.data,
    error: current.error,
    loading: key !== null && current.data === undefined && current.error === undefined,
    reload,
  };
}
