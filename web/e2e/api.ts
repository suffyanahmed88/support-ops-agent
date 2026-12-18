import { type APIRequestContext, expect } from "@playwright/test";

import { emailOf, PASSWORD, type OperatorName } from "./operators";

const API = "http://127.0.0.1:8100";
const tokens = new Map<string, string>();

/** Prepare data by calling the API directly, as one of the demo operators. */
export async function api<T>(
  request: APIRequestContext,
  operator: OperatorName,
  method: "GET" | "POST",
  path: string,
  data?: unknown,
): Promise<T> {
  let token = tokens.get(operator);
  if (!token) {
    const login = await request.post(`${API}/v1/auth/login`, {
      data: { email: emailOf(operator), password: PASSWORD },
    });
    expect(login.status()).toBe(200);
    token = ((await login.json()) as { access_token: string }).access_token;
    tokens.set(operator, token);
  }
  const response = await request.fetch(API + path, {
    method,
    headers: { Authorization: `Bearer ${token}` },
    data,
  });
  expect(response.ok(), `${method} ${path}: ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

export async function openTicket(
  request: APIRequestContext,
  subject: string,
  body: string,
  operator: OperatorName = "agent",
): Promise<string> {
  const ticket = await api<{ id: string }>(request, operator, "POST", "/v1/tickets", {
    customer_email: "customer@customer.example",
    subject,
    body,
  });
  return ticket.id;
}
