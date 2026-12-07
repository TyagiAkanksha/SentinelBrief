# Deployment — Phase 1 target topology (doc of record)

**Status:** finalized at M6 (task-05) with the real resource names below. From here on this file
is the doc of record: the box must match this file and the committed copies under
`infra/deploy/prod/`, or the drift is committed back in the same sitting.

**Paused since 2026-12-05 (owner decision, to cut cost).** The dashboard and the API stay up and
serve the data collected up to the pause; nothing new is ingested or triaged. See
[Paused state](#paused-state-since-2026-12-05) for what is off and how to resume.

It is the same single-host shape the author's AdvisorDesk runs in production (live since
2026-08-09), with the differences listed at the end.

## Why single-host

- AWS App Runner has been closed to new AWS customers since 2026-04-30. Always-on Fargate + ALB
  for six services prices at roughly 2–3× a single small instance.
- One small instance (t3.small, ~$15/month all-in; t3.medium if the six containers are
  memory-bound) runs everything behind Caddy. Phase 2 (Terraform → ECS Fargate, RDS) stays an
  optional M9 after 2+ weeks of uptime — the migration *story* is the point, not the migration.

## Topology

```
Cloudflare DNS (grey-cloud A records → Elastic IP)
        │
   EC2 t3.small (Amazon Linux 2023, inbound 80/443 only, no SSH — SSM only)
        │
      Caddy (auto-HTTPS via Let's Encrypt)
        ├── sentinelbrief.tyagiakanksha.com      → web container    :3000
        └── api.sentinelbrief.tyagiakanksha.com  → api container    :8000
                │
        ┌───────┴────────┬─────────────┐
      worker           postgres        redis
    (ARQ, LLM)        (named volume)  (queue/pubsub)

  + host systemd timer: sentinelbrief-backup (pg_dump → S3) — not a container

Honeypot EC2 (separate VPC/account, SSM only, Cowrie on :22) ──HTTPS POST──► api.sentinelbrief.tyagiakanksha.com/api/v1/alerts
```

- **DNS:** two A records (`sentinelbrief`, `api.sentinelbrief`) point at the instance's Elastic
  IP, both **DNS-only (grey cloud — never Proxied)**: Cloudflare's proxy buffers SSE and adds a
  redundant TLS hop. Re-check each record's proxy icon after saving — the form is known to
  silently reflow to Proxied.
- **TLS:** Caddy obtains and renews Let's Encrypt certificates for both hostnames automatically
  once DNS resolves; nothing to configure in AWS.
- **AWS resources** (us-east-1): the instance, its Elastic IP, a security group allowing inbound
  80/443 only, an IAM instance role/profile granting `AmazonSSMManagedInstanceCore` (management —
  there is no SSH port), `AmazonEC2ContainerRegistryReadOnly` (image pulls), an inline policy
  reading `/sentinelbrief/*` SSM parameters (+ `kms:Decrypt` via ssm) and `s3:PutObject` on the
  backup bucket, and — because `AmazonSSMManagedInstanceCore` already allows `ssm:GetParameter` on
  `Resource: "*"` — an explicit Deny (`infra/deploy/iam/app-host-deny.json`) that narrows that
  grant back to `/sentinelbrief/*`; the Deny, not the inline Allow, is what makes the
  least-privilege claim true (M6 final review I1). Concrete resource names are recorded in the
  table below, filled in by the owner
  at deploy time (`infra/deploy/ec2-single-host.md` step 12).

## Resources (recorded at deploy)

| Resource | Value |
|---|---|
| Region | `us-east-1` |
| AWS account id | `181040156847` |
| App-host VPC id | `vpc-00735b325754614bd` (default VPC) |
| Honeypot VPC id | `vpc-0299952fca49b28e2` (10.99.0.0/24) |
| App-host instance id | `i-0227c9985795b0a55` (t3.small) |
| Honeypot instance id | `i-0d39be212c09e3072` (t4g.nano) — **stopped since 2026-12-05** |
| App-host Elastic IP | `52.3.248.39` |
| Honeypot Elastic IP | none — `54.152.86.189` was released on 2026-12-05 (a resume gets a new address) |
| App-host security group | `sentinelbrief-app` (`sg-076bc72600a052d6a`) |
| Honeypot security group | `sentinelbrief-honeypot` (`sg-07e626008120d8170`) |
| App-host IAM role | `sentinelbrief-app-host` |
| Honeypot IAM role | `sentinelbrief-honeypot-host` |
| S3 backup bucket | `sentinelbrief-backups-181040156847` |
| ECR repositories | `sentinelbrief/api`, `sentinelbrief/web` (`181040156847.dkr.ecr.us-east-1.amazonaws.com`) |
| Domain | `sentinelbrief.tyagiakanksha.com`, `api.sentinelbrief.tyagiakanksha.com` |

## Paused state (since 2026-12-05)

Owner decision of 2026-12-05: stop everything that creates new data or spends LLM tokens, and keep
the dashboard serving what was collected. State at the pause: 11,026 alerts (7,691 triaged, 3,334
failed, 1 pending since 2026-09-19 that was never queued again), last alert received
2026-12-05 21:17:57 UTC.

| What | State during the pause | How it was done (executed 2026-12-05) |
|---|---|---|
| Honeypot instance | stopped; its disk is kept, so Cowrie's data and the shipper's tail position and spool are intact | `aws ec2 stop-instances --instance-ids i-0d39be212c09e3072` |
| Honeypot Elastic IP | released | `aws ec2 disassociate-address`, then `aws ec2 release-address --allocation-id eipalloc-0b3a0845593a868a1` |
| `worker` container | stopped (`Exited (0)`); the queue was empty and no job was in flight | on the box: `docker compose stop worker` |
| Nightly eval workflow | disabled, so no scheduled run | `gh workflow disable nightly-eval.yml` |
| Dashboard notice | on since the 2026-12-06 deploy of `b79c244`: `PAUSED_SINCE: "2026-12-05"` on the `web` container | compose edit, then on the box `docker compose pull api web` and `docker compose up -d api web` |
| `caddy`, `web`, `api`, `postgres`, `redis`, the backup timer | unchanged, running | — |

What still bills: the app host (t3.small), its Elastic IP, both disks (20 GB + 8 GB gp3), ECR image
storage and the S3 backups.

While paused:

- **Never run a bare `docker compose up -d` on the box** — it starts `worker` again. Name the
  services (`docker compose up -d api web`), as the 2026-11-29 deploy did. A reboot does not start
  it: `restart: unless-stopped` honours a manual stop.
- The dashboard shows a paused notice under the header on every page, and the queue page opens no
  stream and shows no "Live" indicator. Both follow from `PAUSED_SINCE` on the `web` container
  (`infra/deploy/env-checklist.md` has the row: keep the date quoted).

### Resuming (not executed — written at the pause)

1. Honeypot: `aws ec2 start-instances --instance-ids i-0d39be212c09e3072`. It needs a public IPv4
   address for outbound 443 (SSM and the ingest POST). Its subnet auto-assigns one at launch;
   whether a stopped instance whose Elastic IP was released gets one on start was not tested. Check
   `PublicIpAddress` in `aws ec2 describe-instances`; if it is empty, run
   `aws ec2 allocate-address --domain vpc` and `aws ec2 associate-address`, and record the new
   address in the table above. Nothing depends on the honeypot's address staying the same. Cowrie
   (`restart: unless-stopped`) and the shipper (`systemctl enable --now` in the runbook) start on
   boot; the shipper resumes from its saved tail position and drains anything spooled.
2. Worker: on the box, `cd /opt/sentinelbrief && docker compose up -d worker`.
3. Nightly eval: `gh workflow enable nightly-eval.yml`.
4. Dashboard notice: delete the `PAUSED_SINCE` line from the `web` service in
   `infra/deploy/prod/docker-compose.yml`, here and on the box (delete it, do not blank it), then
   on the box `docker compose up -d web`. No rebuild is needed.
5. Re-run `infra/deploy/VERIFY.md` — at least `/healthz`, the signed POST from the honeypot host
   reaching `triaged`, and the honeypot hardening check — and delete this section's "paused"
   markers in the same sitting.

## Deploy-day notes

Deviations discovered running `infra/deploy/ec2-single-host.md` for real (2026-09-12), recorded
here so the runbook and reality stay the same document:

- **On-box steps ran via `aws ssm send-command --document-name AWS-RunShellScript`**, not an
  interactive `aws ssm start-session`: the controller's workstation had no `session-manager-plugin`
  installed. `send-command` ran the identical commands as root non-interactively; the runbook's
  SSM-session form (`aws ssm start-session` + `sudo -i`) is equivalent and is what an owner running
  this walkthrough from a workstation with the plugin installed should use.
- **The geoip one-off needs `--no-deps` and a separate rw mount target.** The `api`/`worker`
  services mount `/opt/sentinelbrief/geoip` **read-only**; running the geoip one-off with the same
  compose service and the same mount target collides with that `:ro` mount. The working form uses
  `--no-deps` (skip starting `api`'s dependencies) and mounts a **separate** read-write path (e.g.
  `/tmp/geoip`) that is then copied/moved into `/opt/sentinelbrief/geoip`, never the service's own
  `:ro` mount point.
- **The honeypot VPC resolver negative-caches `NXDOMAIN`.** If the shipper's systemd unit starts
  (and therefore starts resolving `api.sentinelbrief.tyagiakanksha.com`) before the DNS `A` records
  exist, the VPC's default resolver caches the negative answer and keeps returning it for a while
  even after the records are created. Start the honeypot's shipper **after** `resolvectl query
  api.sentinelbrief.tyagiakanksha.com` answers the Elastic IP, or expect to work around it with a
  temporary `/etc/hosts` entry (TLS still validates correctly by SNI) until the negative cache
  expires and the shipper is restarted.

## Secrets: SSM Parameter Store, never in the repo or chat

Secret-bearing values live as SSM `SecureString` parameters under `/sentinelbrief/`:
`DATABASE_URL`, `LLM_API_KEY`, `INGEST_HMAC_SECRET`, `ADMIN_TOKEN`, `ABUSEIPDB_API_KEY`
(optional), `POSTGRES_PASSWORD`, `MAXMIND_LICENSE_KEY` (deploy-time only — used to fetch the
GeoLite2 `.mmdb` into a volume; the file itself is never committed or baked into an image). The
owner writes them from their own terminal; the instance role reads + decrypts them. On the box,
`/opt/sentinelbrief/fetch-secrets.sh` renders **both** files: the api/worker secrets into
`/opt/sentinelbrief/.env`, and `POSTGRES_PASSWORD` alone into its own
`/opt/sentinelbrief/.env.postgres` (both mode 600; prints only counts, never a value). All
**non-secret pinned values** (`ENVIRONMENT=production`, `CORS_ORIGINS`, model ids, thresholds,
`REDIS_URL`, `API_URL`) live in the production compose file (`REDIS_URL` is a non-secret here — no
password on the compose network — even though `Settings` types it `SecretStr`). Caddy's
`request_body { max_size 2MB }` (`infra/deploy/prod/Caddyfile`) parses to the same 2,000,000 bytes
as `INGEST_MAX_BODY_BYTES` and is enforced first, on wire bytes, before the api's own check ever
runs — "outer bound" means enforced first, not larger; never raise the app cap above it.
LLM provider: `anthropic` is the default since v1.8 and `openai` is the optional fallback.
Production runs Claude (`LLM_PROVIDER=anthropic`) since 2026-11-16 — deploy `ad00215`; the
previous OpenAI key is kept in SSM as `/sentinelbrief/LLM_API_KEY_OPENAI_ROLLBACK`.
`LLM_API_KEY` (the SSM `SecureString`) holds the Anthropic key; the compose file pins
`CHEAP_MODEL=claude-haiku-5-5`, `STRONG_MODEL=claude-sonnet-5-5` and a `MODEL_PRICES_JSON`
pricing both (Haiku 5.5 0.10 / 0.50, Sonnet 5.5 2.00 / 10.00 per Mtok; Haiku prompts over 100K
tokens are $0.50 / $2.50), with optional `LLM_EFFORT` and `LLM_MAX_TOKENS`. Change all four
settings (`LLM_PROVIDER`, `LLM_API_KEY`, `CHEAP_MODEL`/`STRONG_MODEL`, `MODEL_PRICES_JSON`) in
ONE deploy — never update the SSM key alone. The nightly-eval `LLM_API_KEY` repo secret holds
the Anthropic key too (since 2026-11-29) and must always match the provider and models pinned in
`.github/workflows/nightly-eval.yml`; a rollback changes that workflow env and the secret
together, and the eval baseline must then be re-recorded (`evals.run --write-baseline
--force-baseline` under the nightly's env). To roll back to OpenAI: the same single deploy
(`LLM_PROVIDER=openai`, OpenAI key parameter, gpt models and prices). Thinking tokens
count as output, so retune `DAILY_TOKEN_BUDGET`. Measure the refusal rate on the golden set (especially
severity >= 4) before any production flip: the safety classifiers can refuse security-payload
content, and a refusal fails the alert closed.
Eval/judge scores from a different model are not comparable to recorded baselines — re-baseline
or keep the judge model fixed.

`infra/deploy/env-checklist.md` (M6) is the authority on every variable: which service needs it,
whether it is a secret, where its value comes from.

## On the box

Everything lives in `/opt/sentinelbrief/`: the production `docker-compose.yml` (six services:
`caddy`, `web`, `api`, `worker`, `postgres`, `redis` — backups are a host-level systemd timer, not
a service), the `Caddyfile`, `fetch-secrets.sh`, and the two rendered files (`.env`,
`.env.postgres`) — `.env` is loaded by `api` and `worker` only, `.env.postgres` by `postgres` only;
the `web` container gets no backend secrets. Deploy/redeploy cycle, via an SSM session:

1. `aws ecr get-login-password | docker login …` (the instance role authorizes the pull).
2. `./fetch-secrets.sh` (only when a parameter changed).
3. `docker compose pull api && docker compose run --rm api uv run alembic upgrade head` when the
   release carries a migration — **before** `up -d`, never via `exec` into the still-running old
   container; see `infra/deploy/prod/README.md` for the exact commands and why the order matters.
4. `docker compose pull && docker compose up -d`.

The GeoLite2 `.mmdb` files are fetched once, deploy-time, as a one-off — never baked into the
image or run automatically at container start: `MAXMIND_LICENSE_KEY` is read from SSM inline (it
is never rendered into a file by `fetch-secrets.sh`) and passed only to a throwaway container that
writes into the `/opt/sentinelbrief/geoip` volume the `api`/`worker` services mount read-only
(`infra/deploy/prod/README.md` has the exact command).

Images are built locally by `infra/deploy/push_ecr.sh`, tagged `latest` **and** the git short SHA;
the production compose file pins the **SHA tags**, so a running service can never silently change
under a rebuild. Each redeploy updates the tag in both the box's copy and the committed copy under
`infra/deploy/prod/`, so at any point in time that file names exactly what is running.

## Forwarded-IP handling

The Caddyfile **overwrites** `X-Forwarded-For` with `{remote_host}` on every proxied request — a
client-supplied chain is discarded wholesale, so the header the API sees is spoof-proof by
construction. Because the `api` container is not host-published (only Caddy reaches it over the
compose network), `FORWARDED_ALLOW_IPS=*` on uvicorn is safe **in this topology and only because
of both properties together** (PRD §10.10). `infra/deploy/VERIFY.md` (M6) carries the live checks:
two real client IPs get separate rate-limit buckets, and forged-XFF requests after bucket
exhaustion stay `429`.

## Data: backups and retention

- Postgres data lives on a named volume on the instance's EBS root (or a dedicated EBS volume if
  growth warrants it).
- A host systemd timer, `sentinelbrief-backup.timer` (03:15 UTC, `Persistent=true`), runs
  `/opt/sentinelbrief/backup.sh` nightly: `pg_dump | gzip` through the running compose `postgres`
  service, uploaded to an S3 bucket with a 30-day lifecycle rule using the instance role — no
  extra image, no AWS credentials in a container. The restore procedure (`gunzip | psql`) and the
  rehearsal script (`restore-rehearsal.sh`) are documented in `infra/deploy/database.md` at M6 and
  rehearsed once.
- Honeypot traffic is voluminous. A retention policy for `alerts.raw` (e.g. keep 90 days of raw
  payloads, keep verdicts forever) is an owner decision recorded in `infra/deploy/database.md`
  before the 48 h M6 soak, not after the disk fills.

## Logs

No CloudWatch integration in Phase 1 — container stdout/stderr stays on the box. Every service in
the production compose file sets `logging: {driver: json-file, options: {max-size: "10m",
max-file: "3"}}` **from day one** (an AdvisorDesk follow-up that SentinelBrief starts with, because
honeypot traffic is chatty). Via SSM: `docker compose logs api --since 1h`. The M6 acceptance check
"no LLM call originates from any public request" is a grep over the `api` container's log for the
LLM client's log line, which must appear only in the `worker` container.

## Honeypot host

- The compose file is `honeypot/docker-compose.yml` (Cowrie only, host port 22 → container 2222,
  `honeypot/etc/cowrie.cfg` bind-mounted read-only). Before every deploy, re-check the image
  digest (`honeypot/README.md` step 4) and re-pin `honeypot/docker-compose.yml`'s `image:` line
  on the box and in the repo in the same sitting if it changed. The full owner-run runbook —
  instance, security group, user data, digest pin, start/verify, what must never be on the host —
  is `honeypot/README.md`.
- Cheapest instance (t3.nano / t4g.nano class) in a **separate VPC or account**. Assume it will be
  fully compromised — that is its job. It shares no credentials with the app host; its only
  secret is `INGEST_HMAC_SECRET`. Its instance role is granted `AmazonSSMManagedInstanceCore` and
  nothing else — but that managed policy allows `ssm:GetParameter` on `Resource: "*"`, so the
  boundary is the explicit Deny attached to the role (`infra/deploy/iam/honeypot-host-deny.json`:
  every `ssm:GetParameter*`/`DescribeParameters` action and `kms:Decrypt` denied on every
  parameter and key in the account). An explicit Deny beats every Allow; without it the role could
  read and decrypt every SecureString in the account (M6 final review C1).
- **SSM-only management, no `sshd` on any port**, so Cowrie (in Docker, `cowrie/cowrie`) owns
  port 22 outright. There is nothing to move to a high port.
- Outbound security group: TCP 443 to any address (the ingest origin and the SSM endpoints are
  what it actually uses; VPC endpoints deferred — reaching only those destinations needs three
  interface endpoints at ≈ $22/month, more than the instance itself, so v1 allows `0.0.0.0/0` on
  443 and the IAM deny above is the compensating control. PRD §15 v1.6).
- The shipper (`honeypot/shipper/`) runs as a systemd unit: tails `cowrie.json`, groups events by
  `session`, posts one signed alert on `cowrie.session.closed`, spools to local disk with
  exponential backoff when the ingest URL is unreachable, and drains the spool in order when it
  returns. Sessions that never close (Cowrie restart) are flushed after an idle timeout. Its one
  secret (`INGEST_HMAC_SECRET`) and the ingest URL live in `/etc/sentinelbrief-shipper.env`
  (root:root, mode 600); its working state — the tail position, the pending spool, and the
  dead-letter sink for a permanently rejected (`401`/`413`/`422`) payload — lives under
  `/var/lib/sentinelbrief-shipper` (`tail.json`, `spool/`, `spool/dead/`), owned by the
  unprivileged `shipper` user and created by systemd's `StateDirectory=` directive.
- `honeypot/assets.yaml` describes the fleet (role, exposure, criticality) for `get_asset_info`.

## Verification

`infra/deploy/VERIFY.md` (M6) is the checklist, in the AdvisorDesk shape: every check is the exact
command to run against the live stack with a block to paste the real output into. It runs checks
0–11: `/healthz`, TLS + security headers, the ingest gates (incl. the body-cap semantics), a
signed POST from the honeypot host reaching `triaged`, CORS allow/deny, the dashboard, the "no LLM
in api logs" grep, backups (S3 object + restore rehearsal + `pg_database_size`), log rotation,
honeypot hardening, Redis degrade/recover, and (from M8) rate limits from two real IPs plus the
forged-XFF check and SSE arriving unbuffered through the custom domain.

## Differences from AdvisorDesk

| AdvisorDesk | SentinelBrief |
|---|---|
| Supabase Postgres (external) | Self-hosted Postgres in compose + nightly `pg_dump` to S3 (honeypot volume would blow through Supabase's free tier) |
| Three containers (api, admin, client) | Six (caddy, web, api, worker, postgres, redis) + a host systemd backup timer |
| Google OAuth admin app | No login anywhere; one admin bearer token for `retriage` only |
| In-memory rate limiter | Redis-backed rate limiter (survives restarts; Redis already present) |
| No second host | Isolated honeypot host, SSM-only, Cowrie on 22 |
| Log rotation staged as a follow-up | Log rotation from day one |
| `DATABASE_URL` override hack in compose | Not needed — Postgres is a fixed compose service |
