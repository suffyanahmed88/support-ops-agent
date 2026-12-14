import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { followRun, type StreamState, type StreamToken } from "./run-stream";
import type { RunEvent } from "./types";

class FakeSocket {
  static all: FakeSocket[] = [];
  sent: unknown[] = [];
  closed = false;
  onopen?: () => void;
  onmessage?: (message: { data: unknown }) => void;
  onclose?: (close: { code: number }) => void;

  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  send(text: string) {
    this.sent.push(JSON.parse(text));
  }
  close() {
    this.closed = true;
  }
  receive(...seqs: number[]) {
    for (const seq of seqs) {
      this.onmessage?.({ data: JSON.stringify({ seq, type: "x", data: {}, created_at: "" }) });
    }
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("WebSocket", FakeSocket);
  FakeSocket.all = [];
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function follow(getToken: () => Promise<StreamToken> = async () => ({ token: "t" }), after = 0) {
  const events: number[] = [];
  const states: StreamState[] = [];
  const tokens = vi.fn(getToken);
  const stop = followRun({
    url: "ws://stream.example/run",
    after,
    getToken: tokens,
    onEvent: (event: RunEvent) => events.push(event.seq),
    onState: (state) => states.push(state),
  });
  return { events, states, stop, tokens };
}

const settle = () => vi.advanceTimersByTimeAsync(0);

async function socketNumber(count: number): Promise<FakeSocket> {
  await settle();
  expect(FakeSocket.all).toHaveLength(count);
  const socket = FakeSocket.all[count - 1]!;
  socket.onopen?.();
  return socket;
}

it("sends the token in a message and continues after the given event", async () => {
  const { events, states } = follow(undefined, 4);
  const socket = await socketNumber(1);
  expect(socket.url).toBe("ws://stream.example/run");
  expect(socket.sent).toEqual([{ token: "t", after: 4 }]);
  socket.receive(5, 6);
  socket.onclose?.({ code: 1000 });
  expect(events).toEqual([5, 6]);
  expect(states).toEqual(["connecting", "live", "finished"]);
});

it("reconnects where it stopped, with a new token, and drops what it has seen", async () => {
  const { events, states, tokens } = follow();
  const first = await socketNumber(1);
  first.receive(1, 2);
  first.onclose?.({ code: 1006 });
  expect(states.at(-1)).toBe("reconnecting");
  await vi.advanceTimersByTimeAsync(1_000);
  const second = await socketNumber(2);
  expect(second.sent).toEqual([{ token: "t", after: 2 }]);
  second.receive(2, 3);
  expect(events).toEqual([1, 2, 3]);
  expect(tokens).toHaveBeenCalledTimes(2);
});

it("waits longer after each failure, up to a limit", async () => {
  vi.spyOn(Math, "random").mockReturnValue(1);
  const { tokens } = follow(() => Promise.reject(new Error("down")));
  for (const pause of [500, 1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000]) {
    await settle();
    const calls = tokens.mock.calls.length;
    await vi.advanceTimersByTimeAsync(pause - 1);
    expect(tokens).toHaveBeenCalledTimes(calls);
    await vi.advanceTimersByTimeAsync(1);
    expect(tokens).toHaveBeenCalledTimes(calls + 1);
  }
});

it.each<[StreamToken, StreamState]>([
  ["signed-out", "signed-out"],
  ["refused", "stopped"],
])("does not insist when the token is %s", async (answer, state) => {
  const { states } = follow(async () => answer);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(states.at(-1)).toBe(state);
  expect(FakeSocket.all).toHaveLength(0);
});

it("ignores messages it does not understand", async () => {
  const { events } = follow();
  const socket = await socketNumber(1);
  for (const data of ["nonsense", "null", "{}", new ArrayBuffer(2)]) socket.onmessage?.({ data });
  expect(events).toEqual([]);
});

it("goes quiet when it is stopped", async () => {
  const { events, states, stop } = follow();
  const socket = await socketNumber(1);
  stop();
  expect(socket.closed).toBe(true);
  socket.receive(1);
  socket.onclose?.({ code: 1005 });
  await vi.advanceTimersByTimeAsync(60_000);
  expect(events).toEqual([]);
  expect(states.at(-1)).toBe("live");
  expect(FakeSocket.all).toHaveLength(1);
});
