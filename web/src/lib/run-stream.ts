import type { RunEvent } from "./types";

/**
 * Follows the live events of one run. The protocol is described in
 * backend/src/support_ops/api/stream.py.
 *
 * The cursor is the number of the last event that was handled. After any interruption the
 * stream continues from there, so no event is lost, and an event that comes twice is dropped.
 */

export type StreamState =
  | "connecting"
  | "live"
  | "reconnecting"
  /** The run has ended and every event was received. */
  | "finished"
  | "signed-out"
  /** Trying again cannot help, for example because the run does not exist. */
  | "stopped";

/** What the server says when asked for a token. Anything else is thrown and retried. */
export type StreamToken = { token: string } | "signed-out" | "refused";

export interface StreamOptions {
  url: string;
  after: number;
  getToken: () => Promise<StreamToken>;
  onEvent: (event: RunEvent) => void;
  onState: (state: StreamState) => void;
}

const CLOSE = { finished: 1000, badRequest: 4400, notFound: 4404 };

const FIRST_PAUSE_MS = 500;
const LONGEST_PAUSE_MS = 30_000;
/** A connection that lasted this long worked, so the next pause is short again. */
const STABLE_AFTER_MS = 10_000;

/** Returns a function that stops following. */
export function followRun(options: StreamOptions): () => void {
  let cursor = options.after;
  let failures = 0;
  let stopped = false;
  let socket: WebSocket | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function end(state: StreamState): void {
    stop();
    options.onState(state);
  }

  function retry(): void {
    if (stopped) return;
    options.onState("reconnecting");
    const pause = Math.min(FIRST_PAUSE_MS * 2 ** failures, LONGEST_PAUSE_MS);
    failures += 1;
    // Jitter keeps all open pages from returning in the same instant after an outage.
    timer = setTimeout(() => void connect(), pause * (0.5 + Math.random() / 2));
  }

  async function connect(): Promise<void> {
    let answer: StreamToken;
    try {
      answer = await options.getToken();
    } catch {
      retry();
      return;
    }
    if (stopped) return;
    if (answer === "signed-out") return end("signed-out");
    if (answer === "refused") return end("stopped");
    open(answer.token);
  }

  function open(token: string): void {
    const current = new WebSocket(options.url);
    let openedAt = 0;
    socket = current;
    current.onopen = () => {
      openedAt = Date.now();
      current.send(JSON.stringify({ token, after: cursor }));
      options.onState("live");
    };
    current.onmessage = (message: MessageEvent<unknown>) => {
      const event = parseEvent(message.data);
      if (stopped || !event || event.seq <= cursor) return;
      cursor = event.seq;
      failures = 0;
      options.onEvent(event);
    };
    current.onclose = ({ code }) => {
      if (stopped) return;
      if (code === CLOSE.finished) return end("finished");
      if (code === CLOSE.badRequest || code === CLOSE.notFound) return end("stopped");
      if (openedAt && Date.now() - openedAt >= STABLE_AFTER_MS) failures = 0;
      retry();
    };
  }

  function stop(): void {
    stopped = true;
    clearTimeout(timer);
    socket?.close();
  }

  options.onState("connecting");
  void connect();
  return stop;
}

function parseEvent(data: unknown): RunEvent | null {
  try {
    const event = JSON.parse(String(data)) as RunEvent | null;
    return typeof event?.seq === "number" && typeof event.type === "string" ? event : null;
  } catch {
    return null;
  }
}
