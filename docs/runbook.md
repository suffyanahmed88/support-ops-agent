# Runbook

This covers what exists today: the API, which also runs the worker, and the dashboard, started from
source as the [README](../README.md#run-it) describes, with PostgreSQL. There are no container images
for the application yet, so deployment, scaling and rollback of a release are not covered here.

Every setting is an environment variable. The backend's are listed in
[`backend/.env.example`](../backend/.env.example), the dashboard's in
[`web/.env.example`](../web/.env.example).

## Before the first start outside development

- Set `SUPPORTOPS_ENVIRONMENT=production` (the default when it is unset) and a
  `SUPPORTOPS_SECRET_KEY` of at least 32 random characters. The API refuses to start otherwise.
- Create the restricted role from [`infra/postgres/init.sql`](../infra/postgres/init.sql) with a
  password of your own. `SUPPORTOPS_DATABASE_URL` must use that role. The API refuses to start with a
  superuser or a role that bypasses row-level security.
- Give the owner role only to migrations, in `SUPPORTOPS_MIGRATION_DATABASE_URL`.
- Do not run `python -m support_ops seed`. It refuses outside development, because the demo
  accounts have a published password.
- Set `SUPPORTOPS_CORS_ORIGINS` to the address of the dashboard, and in the dashboard
  `SUPPORTOPS_STREAM_URL` to a `wss://` address of the API.

## Upgrading the schema

```bash
cd backend
uv run alembic upgrade head     # as the owner role
```

Run it before starting a new version. Until the schema matches the code, `GET /readyz` answers 503
with `schema_out_of_date`. `uv run alembic downgrade -1` reverts the last migration, but it drops
the tables that the migration added, with their data. Once real data exists, fix forward with a
new migration instead.

## Health and metrics

- `GET /healthz`: the process is up. It checks nothing else.
- `GET /readyz`: the database answers and has the expected schema. Otherwise 503, with the reason
  `database_unavailable` or `schema_out_of_date`.
- Metrics in the Prometheus format are served when `SUPPORTOPS_METRICS_PORT` is set, on their own
  port at `SUPPORTOPS_METRICS_HOST` (127.0.0.1 by default). They need no login, so expose that port
  to your monitoring only. A worker started on its own with `python -m support_ops worker` serves
  them too, on the port set for that process.

| Metric | Watch for |
|---|---|
| `supportops_active_runs{status="awaiting_approval"}` | Approvals waiting. They never expire |
| `supportops_active_runs{status="queued"}` | Runs that are not being picked up |
| `supportops_runs_finished_total{outcome="failed"}` | The `reason` label says why |
| `supportops_model_calls_total{outcome!="ok"}` | Timeouts and provider errors |
| `supportops_model_cost_usd_total`, `supportops_model_calls_without_price_total` | Spending, and calls whose cost is unknown |
| `supportops_http_requests_total{status=~"5.."}` | Errors of the API |

`supportops_active_runs` is read from the database every 15 seconds and is NaN when that fails.
The other values are counters of one process and start at zero when it starts.

## Rotating secrets

- **`SUPPORTOPS_SECRET_KEY`**: set the new value and restart the API. Every access token and stream
  token stops working at once, and everybody has to sign in again. There is no overlap period.
- **Database password of the application role**: run
  `ALTER ROLE supportops_app PASSWORD '...'` as the owner, then update `SUPPORTOPS_DATABASE_URL` and
  restart. Connections that are already open keep working until they are closed.
- **Model API key**: change `SUPPORTOPS_ANTHROPIC_API_KEY` or `SUPPORTOPS_OPENAI_API_KEY` and
  restart the process that runs the worker. Runs that fail with `model_access_denied` in between
  have to be started again.

## Backup and restore

The database holds everything, including the audit log. With the PostgreSQL of
`docker-compose.yml`:

```bash
docker compose exec -T postgres pg_dump -U supportops -d supportops --format=custom > backup.dump

docker compose exec -T postgres createdb -U supportops supportops_restored
docker compose exec -T postgres pg_restore -U supportops -d supportops_restored --exit-on-error < backup.dump
```

The restore was tried once on the demo data, into a new database: rows, the schema version and
row-level security came back. A dump does not contain roles. Create `supportops_app` from
`init.sql` first when restoring into a new server, or the grants cannot be restored.

## Common failures

| Symptom | Cause and what to do |
|---|---|
| The API exits with `SUPPORTOPS_SECRET_KEY must be set` | The environment is not `development` and the key is missing or short |
| The API exits with `UnsafeDatabaseRoleError` | `SUPPORTOPS_DATABASE_URL` uses the owner or a superuser. Use `supportops_app` |
| The API exits with a message about `lease_seconds` | It must be at least 10 s longer than the model and gateway timeouts |
| `/readyz` says `schema_out_of_date` | Run the migrations |
| Sign-in answers 429 | More than five attempts per account and address, or 30 per address, in a minute. Wait a minute |
| A run stays `awaiting_approval` | Somebody has to decide in the dashboard. Nothing expires |
| A run failed with `model_unavailable` | The provider was down for all retries. Start a new run |
| A refund is `unresolved` | The gateway's answer never came. Check the payment with the provider; there is no endpoint to record the outcome yet |
| A run page keeps saying "Connection lost. Reconnectingâ€¦" | The API refuses the handshake because the dashboard's address is missing from `SUPPORTOPS_CORS_ORIGINS`, or `SUPPORTOPS_STREAM_URL` is wrong |
| Event streams close with 4429 | More than `SUPPORTOPS_MAX_STREAMS` (100) are open in this process |
