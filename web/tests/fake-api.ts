import { createServer, type RequestListener, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { afterEach, vi } from "vitest";

let server: Server | undefined;

/** Answer the calls that the code under test makes to the API. Ends with the test. */
export async function fakeApi(listener: RequestListener): Promise<void> {
  server = createServer(listener);
  await new Promise<void>((ready) => server?.listen(0, "127.0.0.1", ready));
  const { port } = server.address() as AddressInfo;
  vi.stubEnv("SUPPORTOPS_API_URL", `http://127.0.0.1:${port}/`);
}

export function unreachableApi(): void {
  vi.stubEnv("SUPPORTOPS_API_URL", "http://127.0.0.1:1");
}

afterEach(() => {
  server?.close();
  server = undefined;
  vi.unstubAllEnvs();
});
