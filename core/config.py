"""The single config surface (CONVENTIONS.md §7); `Settings()` constructs with zero env vars.

Every setting has a `.env.example` default. Secrets are `SecretStr` so a `repr()` in a log line
can never leak them. `MODEL_PRICES_JSON` (PRD §6.4 / §7.3) is USD per million tokens, per model
id; it decodes to `Decimal` (never `float`) to avoid precision drift in cost math.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from core.errors import ConfigError


def require_nonempty(name: str, value: str) -> None:
    """Fail fast when a required secret/setting is empty at boot.

    Shared by `api/main.py` and `worker/main.py` (both entrypoints require this exact message).

    Args:
        name: The setting's name, for the error message.
        value: The plaintext value to check.

    Raises:
        ConfigError: When `value` is empty.
    """
    if not value:
        raise ConfigError(f"{name} must not be empty")


class ModelPrice(BaseModel):
    """USD price per million tokens for one model id (PRD §6.4)."""

    input_per_mtok: Decimal
    output_per_mtok: Decimal


class Settings(BaseSettings):
    """Pydantic-settings config surface; zero-env constructible (CONVENTIONS.md §7)."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    llm_api_key: SecretStr = SecretStr("")
    llm_provider: Literal["openai", "anthropic"] = "anthropic"
    """Which SDK serves LLM calls: the official Anthropic SDK (default since v1.8) or, opt-in, the
    OpenAI-compatible client (`openai`: any OpenAI-compatible endpoint, incl. NVIDIA NIM).
    `LLM_API_KEY` holds the key for whichever provider is selected."""
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    """Anthropic adaptive-thinking effort (`output_config.effort`); openai ignores it."""
    llm_max_tokens: Annotated[int, Field(gt=0)] = 4096
    """Anthropic `max_tokens` per call; thinking tokens count against it."""
    llm_base_url: str = "https://api.openai.com/v1"
    """Base URL for the `openai` provider only; ignored under `anthropic`."""
    llm_json_mode: Literal["json_object", "json_schema"] = "json_object"
    llm_timeout_s: Annotated[float, Field(gt=0)] = 60.0
    """Per-request HTTP timeout for one LLM call, in seconds (the SDK retries up to 2 times inside
    one `complete_*` call, so one call can take up to 3× this). Size `TRIAGE_ATTEMPT_TIMEOUT_S`
    above the tool loop's worst case: (TOOL_LOOP_MAX_ITER + 4) calls × this value is the
    theoretical bound; the defaults (10 × 60 s vs 100 s) rely on the attempt deadline cutting a
    pathological loop, which is the intended backstop (M5 ruling R15)."""
    cheap_model: str = ""
    strong_model: str = ""
    escalate_severity_gte: Annotated[int, Field(ge=1, le=5)] = 4
    """Escalate to `strong_model` when the cheap verdict's severity is at least this (PRD §6.4);
    `STRONG_MODEL` empty means routing never fires regardless of this threshold (m5 task-03)."""
    escalate_confidence_lt: Annotated[float, Field(ge=0.0, le=1.0)] = 0.6
    """Escalate to `strong_model` when the cheap verdict's confidence is strictly below this
    (PRD §6.4), independent of `escalate_severity_gte` — either threshold alone triggers
    escalation (m5 task-03)."""
    # NoDecode: pydantic-settings' own complex-field env decoding raises SettingsError on
    # malformed JSON before any field validator runs. Skipping it lets the `mode="before"`
    # validator below do the json.loads itself, so malformed input surfaces as a pydantic
    # ValidationError instead (CONVENTIONS.md §7).
    model_prices_json: Annotated[dict[str, ModelPrice], NoDecode] = Field(default_factory=dict)
    triage_prompt_version: str = "triage-v4"
    judge_prompt_version: str = "judge-v1"
    """Active LLM-as-judge rubric prompt version — a file under `evals/prompts/` (PRD §7.3; m7
    task-03). Never a literal in `evals/judge.py`/`evals/run.py`."""
    environment: str = "development"
    database_url: SecretStr = SecretStr("")
    redis_url: SecretStr = SecretStr("")
    """Redis DSN for the ARQ queue (PRD §4, from M5). SECRET: a deployed URL may embed a
    password."""
    redis_socket_timeout_s: Annotated[float, Field(gt=0)] = 2.0
    """Connect + socket timeout of every api-side Redis call (enqueue, `/healthz` ping), in
    seconds — so a dead Redis fails fast instead of hanging the request (m5 task-01)."""
    triage_job_timeout_s: Annotated[int, Field(ge=1)] = 120
    """ARQ `job_timeout` for one attempt of a triage job (each try gets its own) — the backstop
    behind `triage_attempt_timeout_s`; ARQ's in-progress lease is this + 10 s; worst case per
    alert is `triage_job_max_tries` × this (m5 task-01/02)."""
    triage_attempt_timeout_s: Annotated[float, Field(gt=0)] = 100.0
    """Inner deadline for ONE triage attempt inside the job (m5 final review N-I1). A hung
    attempt becomes a `TimeoutError` the job's `except Exception` boundary sees, so
    `decide_retry` retries it (reason=TimeoutError) or marks the alert `failed` on the last
    try. MUST be below `triage_job_timeout_s`: ARQ's own `job_timeout` cancels from outside
    and records the job failed with NO retry and NO terminal write."""
    worker_max_jobs: Annotated[int, Field(ge=1)] = 4
    """Concurrent triage jobs per worker process — bounds concurrent LLM calls (m5 task-01)."""
    worker_health_check_interval_s: Annotated[int, Field(ge=1)] = 15
    """How often the worker refreshes its Redis health key (`<queue_name>:health-check`, TTL this
    + 1 s); the compose healthcheck probes it every 30 s (m5 task-01)."""
    ingest_hmac_secret: SecretStr = SecretStr("")
    ingest_max_body_bytes: Annotated[int, Field(ge=1)] = 2_000_000
    """In-app cap on a signed ingest request's declared `Content-Length` (m6 task-02). The prod
    Caddyfile's `request_body { max_size 2MB }` (task-03) is the outer, on-the-wire bound; this
    is the api's own defence so an unauthenticated client can never make it buffer an unbounded
    body before the signature is even checked."""
    admin_token: SecretStr = SecretStr("")
    """Bearer token `POST /api/v1/admin/retriage/{alert_id}` requires (PRD §8, m8b task-04).
    SECRET. Empty (the default) means the route always answers `401` — never fail-open."""
    retriage_per_day: Annotated[int, Field(ge=1)] = 20
    """Global cap on `POST /api/v1/admin/retriage/{alert_id}` calls per UTC day, across ALL
    admins, tracked by one Redis counter keyed on the UTC date (m8b task-04). The daily cap is
    checked BEFORE any DB work, so a caller past the cap never even names a real alert id."""
    public_rate_limit_per_min: Annotated[int, Field(ge=0)] = 60
    """Per-client-IP request cap on the public GET routes (`/alerts`, `/alerts/{id}`, `/stats`,
    `/stream`), a rolling one-minute Redis fixed-window counter (PRD §8, §10.10, m8b task-04).
    `0` disables the limiter. The bucket key is the ASGI peer address only — `X-Forwarded-For` is
    never read (Caddy overwrites it and the api is never host-published)."""
    retriage_lock_timeout_ms: Annotated[int, Field(ge=1)] = 3000
    """`SET LOCAL lock_timeout` retriage's row lock waits before giving up, in milliseconds (m8b
    task-04, the M5 task-04 deferral). A row another transaction holds past this deadline answers
    `409 conflict` instead of blocking the request indefinitely."""
    cors_origins: str = "http://localhost:3000"
    alerts_list_cache_ttl_s: int = 15
    stats_cache_ttl_s: int = 60
    alerts_cache_max_entries: int = 1024
    """Bound on the in-process list/stats response cache — the production cache too: a public
    route must never grow the shared Redis (M5 task-05 review I2)."""
    tool_result_max_chars: Annotated[int, Field(ge=1)] = 4000
    """Character budget every tool result is truncated to before it is fed back to the model or
    persisted (PRD §6.3, m4 task-01). One backstop for every tool, not a per-tool setting — see
    the comment in `.env.example`."""
    assets_yaml_path: str = "honeypot/assets.yaml"
    """Path to the static fleet description `get_asset_info` reads (PRD §6.3, m4 task-02).
    Relative paths resolve from the process cwd: the repo root on the host, `/app` (the image's
    `WORKDIR`) in the container — the same string works in both."""
    tool_session_commands_max: Annotated[int, Field(ge=1)] = 40
    """Max commands `get_session_commands` returns from a session; the rest are only reflected in
    `command_count` (PRD §6.3's own example, m4 task-02)."""
    tool_session_downloads_max: Annotated[int, Field(ge=1)] = 10
    """Max downloads `get_session_commands` returns from a session; the rest are only reflected in
    `download_count` (m4 task-02)."""
    tool_command_max_chars: Annotated[int, Field(ge=1)] = 200
    """Max characters each command `get_session_commands` returns is clipped to (m4 task-02)."""
    maxmind_license_key: SecretStr = SecretStr("")
    """MaxMind license key, deploy-time only (PRD §10.8, m4 task-03): read by
    `scripts/fetch_geoip.py` to download the GeoLite2 `.mmdb` files; never used by the running
    api/worker. SECRET."""
    geoip_db_path: str = ""
    """Path to the GeoLite2 Country (or City) `.mmdb` `get_ip_geo_asn` reads for `country` (m4
    task-03). Relative paths resolve from the process cwd: the repo root on the host,
    `/app` (the image's `WORKDIR`) in the container — the same string works in both. Empty ->
    `country` is always null."""
    geoip_asn_db_path: str = ""
    """Path to the GeoLite2 ASN `.mmdb` `get_ip_geo_asn` reads for `asn`/`org` (m4 task-03).
    Empty -> `asn`/`org` are always null."""
    abuseipdb_api_key: SecretStr = SecretStr("")
    """AbuseIPDB API key `lookup_ip_reputation` sends in the `Key` header (PRD §6.3, m4 task-04).
    SECRET, optional: empty -> the tool always answers `unavailable("no_api_key")`."""
    abuseipdb_cache_ttl_s: Annotated[int, Field(ge=1)] = 86400
    """How long a successful `lookup_ip_reputation` answer is cached, in seconds (PRD §6.3: 24 h
    free-tier quota conservation). A failure is never cached."""
    abuseipdb_timeout_s: Annotated[float, Field(gt=0)] = 5.0
    """Per-request timeout for the AbuseIPDB `check` call; the tool loop must not hang on a slow
    vendor (m4 task-04)."""
    abuseipdb_max_age_days: Annotated[int, Field(ge=1, le=365)] = 90
    """`maxAgeInDays` sent to AbuseIPDB's `check` endpoint (AbuseIPDB's own default window, m4
    task-04)."""
    abuseipdb_cache_max_entries: Annotated[int, Field(ge=1)] = 4096
    """Bound on the in-process `lookup_ip_reputation` cache used when no Redis is wired
    (DB-less/test default); the worker's `RedisTTLCache` is bounded by distinct IPs × the 24 h
    TTL — no Redis `maxmemory` is configured on purpose (the instance also holds the ARQ queue)."""
    abuseipdb_quota_backoff_s: Annotated[int, Field(ge=0)] = 900
    """After an AbuseIPDB `429`, skip the vendor for this many seconds — one account-wide flag
    (PRD §6.3), never per-IP; `0` disables the back-off (m5 task-05)."""
    alert_history_max_window_hours: Annotated[int, Field(ge=1)] = 720
    """Largest `window_hours` `get_alert_history` will honor (30 days); bounds the scan the model
    can request over `ix_alerts_src_ip` (PRD §6.3, m4 task-05)."""
    tool_loop_max_iter: Annotated[int, Field(ge=1)] = 6
    """Hard cap on tool-call turns per alert before a tool-less verdict is forced (PRD §6.3, m4
    task-06). Never a literal in `worker/triage.py`."""
    daily_token_budget: Annotated[int, Field(ge=0)] = 0
    """Daily cap on total (input + output) LLM tokens across every call, checked BEFORE each one
    (PRD §10.3, from M8): `0` (the dev default) is unlimited and never blocks.
    `worker/budget.py::check_and_would_exceed` reads this, never a literal; `StatsOut
    .budget_exhausted` mirrors the exact same `>=` threshold for the dashboard banner."""
    triage_job_max_tries: Annotated[int, Field(ge=1)] = 3
    """Total attempts per triage job — the first run plus retries — before the alert is marked
    `failed` (PRD §6.2, m5 task-02). `worker/retry.py::decide_retry` reads this, never a literal."""
    triage_job_backoff_base_s: Annotated[float, Field(ge=0)] = 2.0
    """Delay before the first retry, in seconds; doubles each retry (exponential backoff, PRD
    §6.2, m5 task-02). `worker/retry.py::backoff_seconds` reads this, never a literal."""
    triage_job_backoff_max_s: Annotated[float, Field(ge=0)] = 60.0
    """Cap on the retry delay, in seconds (PRD §6.2, m5 task-02). `worker/retry.py
    ::backoff_seconds` reads this, never a literal."""
    stream_heartbeat_s: Annotated[float, Field(gt=0)] = 15.0
    """How often `GET /api/v1/stream` yields a heartbeat comment while idle, in seconds (PRD §8;
    m8a task-01). On the pinned redis-py 5.3.1 an explicit per-call `timeout=` overrides the
    connection's `socket_timeout`, so the effective idle interval is exactly this value (ruling
    R17 corrects R1's premise; R1's own heartbeat-not-end-of-stream behaviour still holds)."""
    stream_max_clients: Annotated[int, Field(ge=1)] = 50
    """Max concurrent `GET /api/v1/stream` clients per process; each holds one HTTP connection and
    one Redis pub/sub connection. Past this, new requests get a `429 rate_limited` envelope (m8a
    task-01). The cap is per process (`StreamGate` lives on `app.state`): running the API with
    multiple worker processes multiplies the real ceiling by the process count."""
    eval_gate_severity_drop_points: Annotated[int, Field(ge=0)] = 3
    """PRD §7.4 nightly CI gate: `severity_exact` trips when it falls more than this many points
    below the committed baseline's (m7 task-05). Never a literal in `evals/gate.py`."""
    eval_gate_critical_recall_min: Annotated[float, Field(ge=0.0, le=1.0)] = 0.90
    """PRD §7.4 nightly CI gate: `critical_recall` trips when it falls below this absolute floor
    (never baseline-relative, m7 task-05). Never a literal in `evals/gate.py`."""
    eval_gate_cost_rise_fraction: Annotated[float, Field(ge=0.0)] = 0.50
    """PRD §7.4 nightly CI gate: `cost_mean_usd` trips when it rises more than this fraction above
    the baseline's, but only while the run's `model_config` matches the baseline's — a config
    change disables this condition by design (m7 task-05). Never a literal in `evals/gate.py`."""

    @field_validator("model_prices_json", mode="before")
    @classmethod
    def _decode_model_prices_json(cls, value: object) -> object:
        """Decode `MODEL_PRICES_JSON` from its raw env string; ValueError -> ValidationError.

        Args:
            value: The raw env value (a JSON string) or an already-decoded mapping.

        Returns:
            A mapping suitable for `dict[str, ModelPrice]` validation.
        """
        if isinstance(value, str):
            return json.loads(value)
        return value

    @property
    def is_dev(self) -> bool:
        """True unless `environment` is exactly "production" (case/whitespace-insensitive)."""
        return self.environment.strip().lower() != "production"

    @property
    def cors_origin_list(self) -> list[str]:
        """`cors_origins` split on commas, blanks stripped (CONVENTIONS.md §5)."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
