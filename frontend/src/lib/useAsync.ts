import { useCallback, useEffect, useRef, useState } from "react";

import { errorMessage } from "./careerApi";

export type AsyncState<T> =
  | { status: "loading"; data: T | null; error: null }
  | { status: "ready"; data: T; error: null }
  | { status: "error"; data: T | null; error: string };

// Loads data on mount and whenever `deps` change; `reload` refetches
// keeping the current data on screen. Cancelled when the page leaves.
export function useAsync<T>(
  load: (signal: AbortSignal) => Promise<T>,
  deps: unknown[],
  fallbackError = "Could not load this page. Please try again.",
) {
  const [state, setState] = useState<AsyncState<T>>({ status: "loading", data: null, error: null });
  const loadRef = useRef(load);
  loadRef.current = load;
  const controllerRef = useRef<AbortController | null>(null);

  const run = useCallback(async () => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    try {
      const data = await loadRef.current(controller.signal);
      if (!controller.signal.aborted) setState({ status: "ready", data, error: null });
    } catch (err) {
      if (controller.signal.aborted) return;
      setState((previous) => ({ status: "error", data: previous.data, error: errorMessage(err, fallbackError) }));
    }
  }, [fallbackError]);

  useEffect(() => {
    void run();
    return () => controllerRef.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  const setData = useCallback((updater: (current: T) => T) => {
    setState((previous) => (previous.data === null ? previous : { status: "ready", data: updater(previous.data), error: null }));
  }, []);

  return { ...state, reload: run, setData };
}
