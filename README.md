# support-ops-agent

A customer-support operations agent with human approval. An LLM agent investigates a ticket with
tools and proposes actions such as replying, refunding or escalating. A policy written in plain code
decides what may run on its own. Anything riskier pauses the run until a person approves, edits or
rejects it, and then the run continues.

The backend exists and is tested. It does not call a real language model yet: a deterministic
scripted provider plays that part, so the demo and the tests need no API key. Payments go to a
sandbox that moves no money.

## What it does today

- **Persisted agent runtime.** An explicit state machine with step and token budgets, timeouts,
  retries and recovery from invalid tool calls. A run continues after its worker is killed.
- **Policy outside the model.** Allow, needs approval, or deny, based on facts from the database.
  Ticket text is untrusted, and the tests assume the model obeys an injected instruction.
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

## Known limitations

- The scripted provider is not a model. How well a real one handles tickets is untested.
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

- Real LLM providers behind the existing interface, and an evaluation suite for them
- Operator dashboard in Next.js
- Container images for the application, metrics and tracing, and an operations runbook
- Sending replies by email, resolving uncertain refunds, expiring approvals and cancelling runs

## License

[MIT](LICENSE)
