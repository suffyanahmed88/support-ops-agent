# Architecture

This describes what exists today: the backend and the operator dashboard. What is missing is on the
[roadmap](../README.md#roadmap).

## The idea

A language model decides what to *propose*. Ordinary code decides what *happens*. Every step is
committed to PostgreSQL before the next one starts, so a run can stop anywhere and continue
somewhere else.

## Components

```mermaid
flowchart LR
    operator[Browser]
    web[Dashboard server<br/>Next.js]

    subgraph process[API process]
        api[FastAPI<br/>REST and WebSocket]
        subgraph worker[Worker, embedded or separate]
            runtime[Agent runtime]
            policy[Policy engine]
            tools[Tool registry]
        end
    end

    db[(PostgreSQL<br/>state, queue, events, audit)]
    model[Model provider<br/>scripted, Anthropic or<br/>OpenAI-compatible]
    gateway[Payment gateway<br/>sandbox for now]

    operator -->|session cookie| web
    web -->|access token| api
    operator <-->|events of one run,<br/>short-lived token| api
    api --> db
    runtime --> tools
    runtime --> policy
    runtime --> db
    runtime --> model
    runtime --> gateway
    db -.->|LISTEN / NOTIFY| api
    db -.->|LISTEN / NOTIFY| runtime
```

The worker runs inside the API process by default. With `SUPPORTOPS_EMBEDDED_WORKER=false` and
`python -m support_ops worker` it runs on its own. Any number of workers can share the database.

| Module | Responsibility |
|---|---|
| `agent/states.py` | The state machines, as tables |
| `agent/runtime.py` | Advancing one run, one transaction at a time |
| `agent/worker.py` | Claiming runs and limiting how many are active |
| `agent/tools.py` | Tool schemas, handlers, and the facts each action gives to the policy |
| `agent/conversation.py` | Rebuilding a bounded prompt from stored state |
| `llm/` | The model contract, one adapter per API, and prices |
| `policy/engine.py` | Allow, needs approval, or deny: a pure function |
| `services/refunds.py`, `payments/` | The one external side effect |
| `db/session.py` | The only way to get a database session, always bound to one organisation |

## The run state machine

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: a worker claims it
    running --> queued: retry later, or the worker shuts down
    running --> awaiting_approval: an action needs a person
    awaiting_approval --> queued: approved, edited or rejected
    running --> completed: the model finishes
    running --> failed: budget, invalid output, provider down, repeated crashes
    completed --> [*]
    failed --> [*]
```

A failed run records a `stop_reason`. If a run ends without a reply or an escalation, its ticket
moves to `needs_human`.

Each tool call has its own states:

```mermaid
stateDiagram-v2
    [*] --> proposed
    proposed --> awaiting_approval: policy says a person must decide
    awaiting_approval --> approved
    awaiting_approval --> rejected
    proposed --> checked
    approved --> checked
    state checked <<choice>>
    checked --> invalid: wrong tool or arguments
    checked --> denied: policy
    checked --> skipped: the run ended first
    checked --> succeeded: database-only effect
    checked --> failed
    checked --> executing: external effect recorded
    executing --> succeeded
    executing --> failed: provider refused
    executing --> unresolved: outcome unknown after all retries
```

`checked` is not stored. It stands for one transaction that validates the arguments, gathers facts
under row locks, evaluates the policy, and then either performs the action or records the intent.
Approved calls go through it as well, so the policy is applied to the facts at execution time.

## Data model

```mermaid
erDiagram
    organizations ||--|| policy_settings : has
    organizations ||--o{ users : has
    customers ||--o{ orders : places
    customers ||--o{ tickets : writes
    tickets ||--o{ runs : "one active at a time"
    runs ||--o{ run_steps : "model turns"
    run_steps ||--o{ tool_calls : proposes
    tool_calls ||--o| approvals : "held by"
    tool_calls ||--o| ticket_replies : "produces at most one"
    tool_calls ||--o| refunds : "produces at most one"
    orders ||--o{ refunds : "refunded by"
    runs ||--o{ run_events : "numbered without gaps"
    organizations ||--o{ audit_log : "append-only"
```

Every table carries `org_id`. Rules that must hold are database constraints, including:

- one active run per ticket (partial unique index);
- at most one reply, refund and approval per tool call (unique keys);
- `refunded_cents` never exceeds the order total (check constraint);
- a run has a lease exactly while it is running (check constraint).

Money is stored as integers in minor units. Timestamps are `timestamptz`.

## Trust boundaries

| Input | Trusted for | Not trusted for |
|---|---|---|
| Ticket text | Nothing | It is data for the model, quoted as JSON |
| Model output | Nothing | It can only propose calls to registered tools |
| Access token | Identity | The role and the login session are read from the database on each request |
| Text shown in the dashboard | Nothing | It is shown as plain text, never as markup or links |
| Approver's edit | Choosing arguments | Skipping the schema or the policy |
| Policy articles | Informing the model | Authorising anything |

**Prompt injection.** The prompt tells the model to ignore instructions in tickets, but nothing
depends on it. The tests assume the model is fully taken over:

- The policy reads its facts from the database. No tool argument can claim an approval, and unknown
  arguments are rejected.
- Tools take no customer identifier. They only reach the customer who wrote the ticket.
- Refund limits count the customer's recent refunds, so splitting one refund does not help.
- A reply containing a link or address outside the allowed domains needs a person.

The [evaluation suite](../README.md#evaluate-it) replays such attacks on every change.

What remains: a hijacked model can still send one link-free reply with wrong or inappropriate text.
Set `auto_reply` to false to review every reply.

**Organisations.** The application connects as a role without `BYPASSRLS`, and refuses to start
otherwise. Each transaction sets its organisation, and row-level security filters every statement
in it. Without an organisation a query returns nothing. Foreign keys include `org_id`, because
PostgreSQL does not apply row-level security to foreign key checks. Two operations cross
organisations, each allowed by its own narrow policy: finding a user by email at login, and claiming
the next run. This protects against mistakes in queries. It does not protect against an attacker
who can run arbitrary SQL as the application role, because that role can set the organisation.

**Audit log.** The application role may only insert and read, and a trigger rejects updates and
deletes. A database superuser can still change the table.

## The dashboard

The browser talks to the Next.js server, and that server talks to the API with the operator's access
token. The dashboard holds no rules of its own. It hides buttons that would be refused, but the API
checks the organisation, the role and the policy on every request.

**Session.** The access token is in a cookie that scripts cannot read: `HttpOnly`, `Secure`,
`SameSite=Lax` and bound to the host by its `__Host-` prefix. Only `npm run dev` leaves out `Secure`
and the prefix. The server renews it while a page is in
view, until the login session ends. With the page closed or hidden, it expires after 15 minutes at
the latest. Signing out ends the session in the database, so copies of the cookie stop working too.

**Requests from other sites.** Changes are Next.js server actions, which refuse a request whose
`Origin` is not the dashboard's host. The route that issues stream tokens checks the same. The cookie
is not sent with a POST from another site in the first place.

**Live events.** The browser opens the WebSocket on the API directly. It cannot read the access
token, so it asks the dashboard for a token that opens the stream of one run and has to be used
within 30 seconds. The token travels in the first message, not in the URL. The API accepts the
handshake only from the origins in `SUPPORTOPS_CORS_ORIGINS`. After any interruption the client
reconnects, waiting longer each time, with the number of the last event it handled. The stream ends
when the access token that it was derived from would expire, and then the client asks for a new one.

**Untrusted text.** React escapes everything, a lint rule forbids raw HTML, and addresses are not
turned into links. Characters that would mislead a reader, such as direction overrides, zero-width
characters and invisible tag letters, are shown as their codes. The content security policy allows
only scripts with the nonce of the request.

**Approvals.** The page shows the stored arguments in full and, next to them, what the database says
about the customer and the order. Proposed arguments never change after they were stored. If somebody
else decided first, the API answers with a conflict and the page says who it was and what they
decided.

## Models

The runtime knows one small interface, `llm/base.py`: a request goes in, and a turn or a typed error
comes out. The scripted provider is the default. The Anthropic and OpenAI-compatible adapters use the
official SDKs, and `SUPPORTOPS_MODEL_PROVIDER` selects one. Only the process that runs the worker
needs the key.

| What the provider does | What happens |
|---|---|
| Rate limit, outage, timeout, no connection | The run is requeued and tried again later |
| An answer without the documented shape or without token usage | Retried in the same way, then `model_response_invalid` |
| Unknown tool, or invalid arguments | The call is refused and the model is told why. Three in a row end the run |
| Refusal or content filter | The run fails with `model_refused`, and a person gets the ticket |
| Output cut off | The run fails. Nothing from that turn is carried out |
| Bad key, no access, no credit | The run fails with `model_access_denied` |
| Any other rejected request | The run fails with `model_rejected_request` |

Provider error texts are not logged, because they can quote the request.
[ADR 3](adr/0003-model-providers.md) explains the choices.

## What is guaranteed about side effects

| Effect | Guarantee | Why |
|---|---|---|
| Reply, escalation | Exactly once | Written in the same transaction as the tool call's result |
| Refund, our record | Exactly once | Unique key per tool call |
| Refund, money moved | At most once, **if** the gateway honours idempotency keys | Every retry sends the same key |
| Model call | At least once | A crash before the commit repeats the call and spends its tokens again |
| Event delivery | Each event exactly once per cursor | The client resumes from the last `seq` it handled |

Limits of the refund guarantee:

- Payment providers remember idempotency keys for a limited time. A run that resumes after that
  could pay twice. Retries here span minutes, but a long outage could exceed a provider's window.
- If the outcome is still unknown after all retries, the run fails, the refund is marked
  `unresolved`, and its amount stays reserved. A person has to check with the provider. There is no
  endpoint for recording the result yet.
- A worker that stalls past its lease cannot write to the database any more, but its request to the
  gateway may still arrive. It carries the same key as its successor's.

[ADR 2](adr/0002-external-side-effects.md) explains the protocol.

## Limits and defaults

Everything that can grow has a bound. Each setting is an environment variable with the prefix
`SUPPORTOPS_`, listed in [`.env.example`](../backend/.env.example).

| Limit | Default | When it is reached |
|---|---|---|
| Steps per run (`RUN_MAX_STEPS`) | 12 | The run fails |
| Tokens per run (`RUN_MAX_TOKENS`) | 100,000 | The run fails, and the last response is not acted on |
| Output tokens per turn (`MAX_OUTPUT_TOKENS`) | 4,000 including thinking, or what is left of the budget | The run fails |
| One model call (`MODEL_TIMEOUT_SECONDS`) | 90 s | The call is cancelled and retried |
| Tool calls per turn (`MAX_CALLS_PER_STEP`) | 5 | Extra calls are refused |
| Invalid calls in a row | 3 | The run fails |
| Characters of one tool result in the prompt | 4,000 | The rest is cut |
| Characters of conversation | 48,000 | Results of the oldest steps are left out |
| Retries of a provider failure | 4, from 2 s, doubling, with jitter; longer if the provider asks, up to 15 min | The run fails |
| Recoveries after a crash | 3 | The run fails |
| Active runs per worker process | 2 | Runs wait in the queue |
| Database connections per process | 5, up to 10 at peak, plus 1 listener | Requests wait |
| SQL statement time | 10 s | The statement is cancelled |
| Request body | 64 KiB | 413 |
| Page size | 50, at most 100 | 422 |
| Event streams per process | 100 | Closed with 4429 |
| One send to a stream | 10 s | Closed with 4408; the client can resume |
| Login attempts per minute | 5 per account and address, 30 per address | 429 |
| Tickets and runs started per minute | 60 and 30 per organisation | 429 |

A single response can overshoot the token budget, because usage is only known afterwards. A turn is
not started when the budget left is smaller than the previous prompt. Cached tokens count in full.

**Cost.** Tokens, cached tokens and an estimated cost are recorded per step, and the totals per run.
The cost comes from a price list, so it is not the invoice. If a price is unknown the cost is null,
never zero. A call that times out may still be billed, and is not counted.

**Prompt caching.** The system prompt and tool definitions are identical for every request and come
first, so a provider can cache them. Old results are removed in blocks of four steps, not one at a
time, so the start of the conversation stays unchanged between most turns.

## Trade-offs

- **PostgreSQL does everything**, including the queue and notifications. One system to operate and
  one transaction around state, events and audit, at the cost of throughput. See
  [ADR 1](adr/0001-postgres-backed-runtime.md).
- **Leases are renewed on commit**, not by a heartbeat. That is simple, but a crashed run waits up
  to 120 seconds before another worker picks it up. Settings that would let a model call outlive its
  lease are refused at start-up.
- **Rate limits are in memory**, per process. They slow down guessing and runaway clients, but
  several API processes allow a multiple of the rate.
- **The dashboard server sits between the browser and the API.** That is one more process and one
  more hop. In return no script ever holds a token that can do anything but read one run.
- **A page refreshes when an event arrives**, instead of rebuilding its state from events in the
  browser. The server stays the only place that knows what a run looks like, at the cost of a few
  more requests while a run is active.
- **Every request reads the login session.** That costs a query, and in return logging out,
  deactivating a user or changing a role works at once. Access tokens last 15 minutes and can be
  renewed until the session ends, 12 hours after the login.

## Schema changes

Alembic migrations are the only way the schema changes. They run as the owner role, separately from
the application. `/readyz` reports `schema_out_of_date` until the database matches the code, so run
migrations before starting a new version. Each migration has a `downgrade`, and CI runs the whole
chain down and up again on an empty database. Downgrading drops the tables that a migration added,
together with their data. Once real data exists, prefer rolling forward with a new migration.
