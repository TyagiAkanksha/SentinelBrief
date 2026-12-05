# SentinelBrief

An LLM-powered triage layer for security alerts. It ingests real attacker sessions from a
self-hosted SSH honeypot (Cowrie), lets a model gather context through tool calls, and gives
analysts a ranked, explained queue instead of raw JSON — with a published evaluation harness
measuring how well it does.

**Status:** M7 (eval hardening) complete — the nightly gate runs against real golden-set v2 results
(`docs/results.md`). Phase-1 deploy at `https://sentinelbrief.tyagiakanksha.com` triaged real
Cowrie traffic from 2026-09-12 until the pause (48 h soak passed 2026-09-14). M8 (live dashboard
with SSE updates, `/stats`/`/about`, per-IP rate limiting, admin-gated capped retriage, a daily
token-budget breaker, and the dark/light UI below) is in progress. The build plan lives in [`docs/plans/`](docs/plans/README.md); the spec is
[`PRD.md`](PRD.md).

**Paused since 2026-12-05** to cut running cost. The dashboard at
`https://sentinelbrief.tyagiakanksha.com` stays up and shows the 11,026 alerts collected up to the
pause; the honeypot, the triage worker and the nightly eval are off, so nothing new arrives. What is
off and how to resume: [`docs/deployment.md`](docs/deployment.md) → "Paused state".

[![nightly-eval](https://github.com/TyagiAkanksha/SentinelBrief/actions/workflows/nightly-eval.yml/badge.svg)](https://github.com/TyagiAkanksha/SentinelBrief/actions/workflows/nightly-eval.yml)
A nightly job (disabled during the pause; the badge shows its last run) replays the golden-set v2 harness and fails the build on a PRD §7.4 regression against the committed baseline (`docs/results.md` § Gate). The gate is proven to bite: a deliberately worsened prompt (`triage-v5-worse`, inverted severity rubric, kept on the never-merged `proof/m7-worsened-prompt` branch) fails it on severity_exact (1.00 → 0.04) and critical_recall (1.00 → 0.00) — see the `triage-v5-worse` row in the results table.

## What it does

1. The honeypot's log shipper posts one HMAC-signed alert per attacker session.
2. A worker runs a triage pipeline: a cheap model reads a session summary, may call enrichment
   tools (IP reputation, geo/ASN, alert history, session commands, asset info), and returns a
   structured **verdict** — severity 1–5, category, confidence, reasoning, recommended action.
   Low-confidence or high-severity verdicts are re-run on a stronger model.
3. A public, read-only dashboard (dark/light, a theme toggle in the header) shows the queue with
   live updates over SSE (falls back to 30 s polling), a `/stats` page (volume over time, severity
   and category distribution, cost/alert trend, p95 latency, escalation rate), an `/about` page for
   a 60-second read, and the full tool-call trace per alert.
4. An evaluation harness scores every prompt/model change against a labeled golden set and
   publishes the numbers — including the ones that got worse — to [`docs/results.md`](docs/results.md).
   The current v2 labels are model-generated (disclosed there as a model-tier agreement metric, not
   human ground truth).
5. Operational guardrails: a per-IP rate limiter on every public `GET`, an admin-token-gated
   retriage endpoint capped at a global daily count, and a daily token-budget circuit breaker that
   leaves alerts `pending` and shows a dashboard banner once tripped.

The human always decides. The system never blocks, quarantines, or responds automatically.

**What it does not do** (PRD §1.4 non-goals): no multi-source connectors (one source — our own
Cowrie honeypot); no automated response (blocking IPs, isolating hosts); no multi-tenancy, user
accounts, or billing; no pgvector/semantic search (historical lookup is exact-match SQL); no
real-time fine-tuning or feedback loops; no mobile app.

## Architecture

```
┌─────────────┐   HMAC-signed    ┌──────────────────────────────────────┐
│ Honeypot VM │   HTTPS POST     │              App host                │
│  (Cowrie)   ├─────────────────►│  ┌─────────┐  enqueue  ┌──────────┐  │
│ log shipper │                  │  │ FastAPI ├──────────►│  Redis   │  │
└─────────────┘                  │  └────┬────┘           └────┬─────┘  │
                                 │       │ write raw           │ dequeue│
                                 │  ┌────▼────────┐      ┌─────▼──────┐ │
                                 │  │  PostgreSQL │◄─────┤ ARQ worker │ │
                                 │  └────┬────────┘ write│ (tool loop │ │
                                 │       │        verdict│  + LLM)    │ │
                                 └───────┼───────────────┴────────────┘ │
                                         │ read-only queries
                                 ┌───────▼────────┐
                                 │ Next.js (Caddy) │◄── public, read-only
                                 └────────────────┘
```

Invariants: ingest answers `202` in under 100 ms and all LLM work happens in the worker; no
public request path can ever trigger an LLM call; the honeypot host shares nothing with the app
host except one HMAC secret. Deployment topology: [`docs/deployment.md`](docs/deployment.md).

## Dev quickstart

### Prerequisites

- Docker + Docker Compose v2 (developed with Docker 29 / Compose v5)
- [uv](https://docs.astral.sh/uv/) — for running the Python gates outside a container
- Node 24 + [pnpm](https://pnpm.io/) via corepack (`corepack enable`) — for the dashboard gates

### 1. Configure environment

```sh
cp .env.example .env
```

Fill in `.env` — every variable is documented inline and in PRD §4/§8/§10. Generate the ingest
secret (required in every environment; the API refuses to boot with it empty):

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set `LLM_API_KEY` to your Anthropic key. `.env.example` already carries the Claude defaults:
`LLM_PROVIDER=anthropic`, `CHEAP_MODEL=claude-haiku-5-5`, `STRONG_MODEL=claude-sonnet-5-5` and a
`MODEL_PRICES_JSON` pricing both (Haiku 5.5 $0.10 in / $0.50 out, Sonnet 5.5 $2.00 / $10.00 per
1M tokens; Haiku 5.5 prompts over 100K tokens are priced $0.50/$2.50 per MTok). **Never commit
`.env`** (it is gitignored; only `.env.example` is tracked).

Thinking tokens count as output, so `DAILY_TOKEN_BUDGET` may need retuning. Measure the refusal
rate on the golden set before any production flip: the Anthropic safety classifiers can refuse
security-payload content, and a refusal fails the alert closed. Optional: `LLM_EFFORT` (`low`
default) and `LLM_MAX_TOKENS` (`4096` default). A model id that disagrees with the provider (e.g.
`gpt-*` with `anthropic`) fails at boot. Production runs the Anthropic provider since 2026-11-16
(owner decision; deploy `ad00215`). **Caution:** scores across different models are not
comparable; eval and judge scores produced with a different model than the recorded baselines
need a re-baseline, or keep the judge model fixed.

**Using OpenAI or NVIDIA NIM instead (optional fallback).** Any OpenAI-compatible endpoint still
works. In `.env` set `LLM_PROVIDER=openai`, `LLM_API_KEY` to that provider's key, `CHEAP_MODEL`
(and `STRONG_MODEL`) to its model ids, and the matching `MODEL_PRICES_JSON` entries.
`LLM_BASE_URL` (read by the `openai` provider only) defaults to OpenAI; point it at NVIDIA NIM's
`https://integrate.api.nvidia.com/v1` with a free key. Switch all four settings (`LLM_PROVIDER`,
`LLM_API_KEY`, `CHEAP_MODEL`/`STRONG_MODEL`, `MODEL_PRICES_JSON`) in ONE deploy; rolling back to
Claude is the same switch in reverse.

`Settings` (`core/config.py`) never loads `.env` itself — the compose `api` and `worker` services
do, via `env_file`. Every host-side command below (step 2, `scripts/seed_dev.py --live`, `worker.
triage_one`) reads plain environment variables, so load `.env` into your shell first:

```sh
set -a; . ./.env; set +a   # host-side commands read the environment only; Settings never loads .env
```

### 2. Run the core loop

```sh
uv sync
uv run python -m worker.triage_one fixtures/alerts/alert1.json
```

Prints one JSON document: the validated verdict plus model, prompt version, token, cost and
latency fields.
Exit codes: `0` on success; `1` on a config, LLM, or invalid-input error; `2` when the verdict
still fails validation after its one retry.

### 3. Run the stack

```sh
docker compose -f infra/docker-compose.yml up -d --build                    # postgres, api, web, redis, worker
docker compose -f infra/docker-compose.yml run --rm api uv run alembic upgrade head
curl -s localhost:8000/healthz                                              # {"status":"ok","db":"ok","redis":"ok"}
curl -s localhost:3000/healthz                                              # {"status":"ok"}
# A stopped Redis turns the api unhealthy: 503 with {"status":"degraded",...,"redis":"error"}
# Seed a browsable queue: 5 fixtures + 20 golden v1 sessions through the real pipeline with the fake LLM
# (add --live to spend real tokens with LLM_API_KEY / CHEAP_MODEL / MODEL_PRICES_JSON exported
# (see step 1); a re-run creates nothing).
uv run python scripts/seed_dev.py --database-url postgresql://sentinel:sentinel@127.0.0.1:5432/sentinelbrief   # created=25 skipped=0 failed=0
# Open http://localhost:3000/alerts in a browser — the queue; click an IP for the detail page
curl -s 'localhost:8000/api/v1/alerts?page_size=5' | python3 -m json.tool | head -30
# keeps the secret out of shell history and out of this file
export INGEST_HMAC_SECRET=$(grep '^INGEST_HMAC_SECRET=' .env | cut -d= -f2-)
uv run python scripts/post_alert.py fixtures/alerts/alert4.json   # 200 {"created": false} — already seeded; dedup by fingerprint (a session with a new session_id gets 202 {"status": "pending"} and is enqueued to the worker)
docker compose -f infra/docker-compose.yml logs worker | tail                                          # the ARQ job line, once the worker picks it up
curl -s localhost:8000/api/v1/alerts/<id>                                                              # "status":"triaged" within a few seconds
docker compose -f infra/docker-compose.yml exec postgres psql -U sentinel -d sentinelbrief \
  -c "select count(*) from alerts; select count(*) from verdicts;"   # 25 and 25
```

Migrations are **never** run at container startup — the `alembic upgrade head` line above is the
only DDL path.

Triage jobs are idempotent: restarting or `docker kill`-ing the worker mid-job just re-runs the
interrupted job without duplicating verdicts (the attempt holds a row lock and skips alerts that
are no longer `pending`).

#### Enrichment tools (optional)

```sh
uv run python scripts/fetch_geoip.py   # needs MAXMIND_LICENSE_KEY exported (step 1); writes infra/geoip/GeoLite2-Country.mmdb and GeoLite2-ASN.mmdb, never committed
```

Then set `GEOIP_DB_PATH=infra/geoip/GeoLite2-Country.mmdb` and
`GEOIP_ASN_DB_PATH=infra/geoip/GeoLite2-ASN.mmdb` in `.env` (the compose `api` and `worker`
services mount `infra/geoip` read-only at the same path — the worker is where the tool runs).
`ABUSEIPDB_API_KEY` is optional too. Without keys both tools answer `{"unavailable": true}`.

### 4. Tear down

```sh
docker compose -f infra/docker-compose.yml down     # add -v to drop the database volume too
```

**Clean-clone timing:** a fresh directory, `git clone`, `cp .env.example .env`, filling the three
values above, `docker compose up -d --build`, the migrate one-off, and the first successful triage,
timed end to end (target: under 10 minutes). These exact commands are verified in the quickstart
above; the same compose file builds the live production deploy and the local dev stack, so the
build+run path is exercised continuously. The single stopwatch run is an owner step — measure it on
a machine with enough memory to build the `api` and `web` images together (the CI/dev sandbox here
is memory-constrained for a simultaneous double image build) and record the wall-clock here.

## Gates (run before every commit that touches the relevant tree)

Python (repo root):

```sh
# One-time: a dedicated Postgres for the test DB and a dedicated Redis for the test suite (both
# suites skip without their URL and CI fails on any skip). Never point TEST_REDIS_URL at the dev
# compose Redis (6379) — the Redis fixtures flushdb it before AND after every test.
docker run -d --name sentinelbrief-test-db -e POSTGRES_USER=sentinel -e POSTGRES_PASSWORD=sentinel -e POSTGRES_DB=sentinelbrief_test -p 127.0.0.1:5434:5432 postgres:16
docker run -d --name sentinelbrief-test-redis -p 127.0.0.1:6380:6379 redis:7-alpine
export TEST_DATABASE_URL=postgresql://sentinel:sentinel@127.0.0.1:5434/sentinelbrief_test TEST_REDIS_URL=redis://127.0.0.1:6380/0
uv run ruff check --no-cache .
uv run ruff format --check .
uv run mypy --no-incremental
uv run lint-imports
uv run pytest -q --cov=api --cov=worker --cov=core --cov=evals --cov=sentinelbrief_shipper --cov-fail-under=90
```

Frontend:

```sh
pnpm -C web lint
pnpm -C web type-check
pnpm -C web format:check
pnpm -C web test
```

Live-API smoke tests are opt-in: `uv run pytest -m live`.

## Evaluation

```sh
# external tools replay tests/fixtures/tools (override with --tool-fixtures DIR)
uv run python -m evals.run --golden evals/golden/v1.jsonl --prompt triage-v1 --prompt triage-v2
```

Each `--prompt` value runs the full pipeline over the golden set and produces one comparable row
in the printed table; the full per-case results land as JSON under `evals/results/` (gitignored).
Golden set v1 is synthetic and its numbers are never published; v2 is real honeypot traffic and is
the only source of the numbers in [`docs/results.md`](docs/results.md) *(from M7)*. The current v2
rows are AI-labeled (`labeled_by="ai"`), disclosed there as a model-tier agreement metric, not human
ground truth; human labeling remains the intended upgrade.
`--strong-model` wires the same two-tier routing (PRD §6.4) into the run, defaulting to
`STRONG_MODEL`; the printed table's `escalation_rate` column reports the fraction of cases each
run escalated to the strong model.

Metrics computed on every run (PRD §7.3; `evals/scoring.py`):

- Severity exact-match % and within-±1 %.
- Per-severity precision/recall, a 5×6 confusion matrix, and category confusion (per-run JSON;
  not results-table columns).
- Macro-F1 over severity bands with labeled support.
- Critical recall (labeled severity ≥ 4) — the security-relevant number.
- Escalation precision/recall, escalation rate to the strong model, category accuracy.
- Cost (mean/p95/total USD) and latency (p50/p95 ms).
- LLM-as-judge reasoning quality (mean, % scoring ≤2) and injection-tagged pass rate, when judged.

`--database-url URL [--schema NAME]` additionally writes one `eval_runs` row per `--prompt` value
scored, carrying the full metrics blob and the run's effective model configuration.

### Evals — labeling v2

Golden set v2 can be labeled two ways, both honestly recorded in each row's `labeled_by`. The
intended path is **human**: `python -m evals.sample` draws a stratified, verdict-blind candidate
file from the live database, and `python -m evals.label_tool label` walks it one case at a time,
appending `labeled_by: "human"` rows from typed input only. For the current published run the
owner chose the **AI-labeled** path (2026-09-18): `python -m evals.ai_label` labels each candidate
with a strong model, writing `labeled_by: "ai"` — so the results measure the cheap tier against
strong-tier labels (a model-tier agreement metric, disclosed in `docs/results.md`), not human
ground truth. The two provenances never mix silently; the rubric, the
seven categories (including the `brute_force`-vs-`reconnaissance` tie-break) and the full
labeling workflow, including the 10 % re-review a week later, are in
[`docs/labeling-guide.md`](docs/labeling-guide.md).

## Deployment

Target topology, secrets handling, backups and the verification checklist:
[`docs/deployment.md`](docs/deployment.md). The owner-run walkthrough that brings up both hosts
end to end: [`infra/deploy/ec2-single-host.md`](infra/deploy/ec2-single-host.md), verified against
[`infra/deploy/VERIFY.md`](infra/deploy/VERIFY.md). Scripts and synced production config land
under `infra/deploy/` at M6: `push_ecr.sh` (build + push both images to ECR), `env-checklist.md`
(every variable, its secrecy and its source), and the synced copies of what runs on the box under
`infra/deploy/prod/` (`docker-compose.yml`, `Caddyfile`, `fetch-secrets.sh`, `README.md`). The
honeypot host's owner-run runbook: [`honeypot/README.md`](honeypot/README.md).

## Working on the repo

- Spec: [`PRD.md`](PRD.md). Conventions: [`CONVENTIONS.md`](CONVENTIONS.md) (Python),
  [`docs/FRONTEND-CONVENTIONS.md`](docs/FRONTEND-CONVENTIONS.md) (web).
- Build plan and execution model: [`docs/plans/README.md`](docs/plans/README.md).
- Claude Code users: [`CLAUDE.md`](CLAUDE.md) plus the agents, skills and rules in `.claude/`.

## Implementation notes

_(Appended by tasks as decisions are made; empty until M0.)_

## License

MIT — see [`LICENSE`](LICENSE).
