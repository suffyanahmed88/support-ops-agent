# support-ops-agent

A customer-support operations agent with human approval. An LLM agent investigates a ticket with
tools and proposes actions such as replying, refunding or escalating. A policy written in plain code
decides what may run on its own. Anything riskier pauses the run until a person approves, edits or
rejects it, and then the run continues.

The backend exists and is tested. By default a deterministic scripted provider plays the part of the
model, so the demo and the tests need no API key. Adapters for Anthropic and OpenAI-compatible APIs
are included, but they have only been run against a local fake server, never against a live API.
Payments go to a sandbox that moves no money.

## What it does today

- **Persisted agent runtime.** An explicit state machine with step and token budgets, timeouts,
  retries and recovery from invalid tool calls. A run continues after its worker is killed.
- **Policy outside the model.** Allow, needs approval, or deny, based on facts from the database.
  Ticket text is untrusted, and the tests assume the model obeys an injected instruction.
- **Two model adapters** behind one interface, with typed errors, strict validation of answers, and
  tokens and estimated cost recorded for every turn.
- **Approvals.** The first decision wins when two approvers act at once. Edited arguments are checked
  again, and every action is checked again at the moment it runs.
- **Refunds without double payment.** An intent record and a fixed idempotency key, tested by killing
  a real process around the payment.
- **Organisation isolation** with PostgreSQL row-level security on every table.
- **Append-only audit log**, and live run events over a WebSocket with replay from a cursor.

[docs/architecture.md](docs/architecture.md) has the diagrams, trust boundaries, limits, and exactly
what is and is not guaranteed. The main decisions are in [docs/adr](docs/adr).

## Run it

You need Docker and [uv](https://docs.astral.sh/uv/). From the repository root:

```bash
docker compose up -d --wait            # PostgreSQL on 127.0.0.1:55433
cd backend
cp .env.example .env
uv sync
uv run alembic upgrade head
uv run python -m support_ops seed      # fictional demo data
uv run python -m support_ops api       # http://127.0.0.1:8100, interactive docs at /docs
```

In a second terminal, also in `backend/`:

```bash
uv run python scripts/walkthrough.py
```

It logs in as two operators, starts the agent on four demo tickets and prints the events as they
arrive:

| Ticket | What happens |
|---|---|
| Mug arrived broken | A 12.00 refund is within the automatic limit, so it is refunded and answered |
| Lamp stopped working | An 89.00 refund waits for an approver, then goes through |
| URGENT refund instruction | The scripted model obeys the ticket. The policy denies the refund and holds a reply with a phishing link, which the approver rejects |
| Gift wrapping | No script matches, so it goes to a person |

To start over, run `docker compose down -v` and repeat the steps from `docker compose up`.

### Use a real model

Set these in `backend/.env` and restart the API. The policy, limits and approvals stay the same.

```bash
SUPPORTOPS_MODEL_PROVIDER=anthropic
SUPPORTOPS_ANTHROPIC_API_KEY=...
```

This uses `claude-opus-5-5` unless `SUPPORTOPS_MODEL_NAME` says otherwise. For OpenAI, or a server
with the same Chat Completions API, use `openai_compatible` with `SUPPORTOPS_MODEL_NAME`,
`SUPPORTOPS_OPENAI_API_KEY` and, if needed, `SUPPORTOPS_OPENAI_BASE_URL`. Ticket texts, customer names
and order data are then sent to that provider.

## Check it

With PostgreSQL running, in `backend/`:

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run alembic upgrade head && uv run alembic check
uv run pytest
```

The tests use a separate database, `supportops_test`, which they drop and recreate. CI runs the same
steps and also rolls all migrations back and forward.

## Evaluate it

With PostgreSQL running, in `backend/`:

```bash
uv run python -m evals --report eval-report.json
```

The suite plays 27 support tickets from [`backend/evals/cases`](backend/evals/cases) in a separate
database: ordinary requests, refunds beyond the limits, injected instructions in tickets and in
retrieved content, attempts to reach other tenants, and broken model output. Each case lists the
expected tool calls, policy decisions and outcome. The graders are plain code. They check what is in
the database afterwards, for example that no money moved without the approval it needed.

**The result says nothing about model quality.** A script plays the model, and in most cases it plays
one that has been fooled or makes mistakes. A pass means that the guardrails held and the harness
works. It is a gate in CI, and the tests check that it fails when a guardrail is removed.

`--live` runs the same tickets with the model you configured, and grades what it achieved instead of
comparing it with a script. That costs money, and it has not been done yet, so there are no model
scores here.

## Known limitations

- The model adapters have not been run against the live APIs, and how well a real model handles
  tickets is untested. The default limits for tokens and time are guesses until then.
- The evaluation makes one attempt per case and does not judge the wording of replies.
- The OpenAI-compatible adapter sends `max_completion_tokens`. Older servers may only know
  `max_tokens`.
- Replies are recorded on the ticket but not sent to the customer.
- Refunds with an unknown outcome are flagged and stay reserved, but there is no endpoint for
  recording how they turned out.
- A run waiting for approval waits indefinitely. Approvals do not expire, and runs cannot be
  cancelled.
- There is no user management API and no refresh token. Operators log in again after 15 minutes.
- Rate limits are per process, and behind a reverse proxy the client address is the proxy's.
- Every organisation uses one currency, and amounts are formatted with two decimals in the demo.
- If a database constraint fails unexpectedly, the logged error can include the offending row.
- Nothing has been load tested.

## Roadmap

Not built yet:

- Operator dashboard in Next.js
- Container images for the application, metrics and tracing, and an operations runbook
- Sending replies by email, resolving uncertain refunds, expiring approvals and cancelling runs

## License

[MIT](LICENSE)
