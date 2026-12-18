# ai-org-insights

One CLI for the questions AI-API org admins actually ask: what did we spend, who is using it, which keys are stale or wider than they should be, and did this month spike?

It talks to the **OpenAI organization admin API** and the **xAI Management API** through one data model, then prints a combined cost view across both. Run it by hand or from cron. No spreadsheet, no tenant-specific rules.

Built with [Grok Build](https://x.ai).

## Install

Python 3.10+.

```bash
pip install -e ".[dev]"
aoi --demo doctor
```

`aoi` and `ai-org-insights` are the same command. `python -m ai_org_insights` works too.

Parquet export is optional:

```bash
pip install -e ".[parquet]"
```

## Configure

Precedence is **command-line flags, then environment variables, then a YAML file**.

| Variable | Purpose |
| --- | --- |
| `OPENAI_ADMIN_KEY` | OpenAI admin key (not a normal project key) |
| `OPENAI_ORG_ID` | OpenAI organization id |
| `XAI_MANAGEMENT_KEY` | xAI management key (not an inference key) |
| `XAI_TEAM_ID` | xAI team id |
| `XAI_TEAM_NAME` | Label used when the team is shown as a project |
| `AOI_CONFIG` | Path to a YAML config file |
| `AOI_CACHE_DIR` | Cache and snapshot directory (default `.aoi-cache`) |
| `AOI_BUDGET_USD` | Combined month-to-date budget |
| `AOI_OPENAI_BUDGET_USD` / `AOI_XAI_BUDGET_USD` | Per-provider budgets |
| `AOI_SPIKE_RATIO` | Recent window divided by the prior window (default `2`) |
| `AOI_SPIKE_MIN_USD` | Minimum dollar increase before a spike alerts (default `1`) |
| `AOI_SPIKE_WINDOW_DAYS` | Window length (default `7`) |
| `AOI_WEBHOOK_URL` | POST JSON when `watch` alerts |
| `AOI_METADATA` | CSV or YAML project owners and budgets |

A sample file is in [`examples/config.yaml`](examples/config.yaml). Put secrets in the environment. See [`.env.example`](.env.example).

If `./aoi.yaml`, `./ai-org-insights.yaml`, or `~/.config/ai-org-insights/config.yaml` exists, it is loaded automatically.

### Project metadata

Owners and budgets used to live in per-project spreadsheets. Pass a CSV or YAML file instead. The loader is a small `ProjectMetadataSource`; a CSV or YAML file is the built-in implementation.

```yaml
projects:
  - provider: openai
    project_id: proj-demo-atlas
    name: Atlas research
    owner: ada@example.com
    budget_usd: 200
  - provider: xai
    project_id: team-demo0001
    name: Demo research team
    owner: ada@example.com
```

CSV columns: `provider,project_id,name,owner,budget_usd`.

## Demo mode

`--demo` (or `AOI_DEMO=1`) runs both providers from fictional fixtures. No keys are read and nothing is sent to a live API. `AOI_NOW` freezes the clock so the sample month stays put. Every id below is invented.

```bash
AOI_NOW=2026-12-11T12:00:00+00:00 aoi --demo costs --month 2026-12
```

```text
openai org-demo0001  2026-12  project total 360.00 USD

By project
project             owner            amount_usd  share
------------------  ---------------  ----------  -----
Atlas research      ada@example.com  310.00      86.1%
Beacon experiments  ada@example.com  50.00       13.9%

By line item
line_item           amount_usd  share
------------------  ----------  -----
gpt-4.1             310.00      82.7%
gpt-4.1-mini        50.00       13.3%
batch api, storage  15.00       4.0%

Check
                 amount_usd
---------------  ----------
project total    360.00
line item total  375.00
difference       15.00

By user: no per-user amounts in this response. Use `aoi usage` for activity.

xai team-demo0001  2026-12  project total 40.00 USD

By project
project             owner            amount_usd  share
------------------  ---------------  ----------  ------
Demo research team  ada@example.com  40.00       100.0%

By line item
line_item    amount_usd  share
-----------  ----------  ------
Chat grok-4  40.00       100.0%

Check
                 amount_usd
---------------  ----------
project total    40.00
line item total  40.00
difference       0.00

By user: no per-user amounts in this response. Use `aoi usage` for activity.

By API key
api_key              amount_usd  share
-------------------  ----------  -----
key-demo-xai-scoped  30.00       75.0%
key-demo-xai-wild    10.00       25.0%

Combined 2026-12
provider  project_usd  line_item_usd  difference
--------  -----------  -------------  ----------
openai    360.00       375.00         15.00
xai       40.00        40.00          0.00
combined  400.00       415.00         15.00
difference = line item total - project total
```

The project total is spend grouped by project. The line item total is a separate query grouped only by line item, so a charge with no project stays visible. `difference` is the line item total minus the project total. In the demo, that 15.00 is `batch api, storage`. `aoi trend` and `aoi watch` keep using the project total.

Monthly trend for the same clock:

```text
month    openai  xai     combined  mom
-------  ------  ------  --------  ------
2026-10  465.00  124.00  589.00    -
2026-11  450.00  120.00  570.00    -3.2%
2026-12  360.00  40.00   400.00    -29.8%
```

December is month-to-date through 10 December, so it is lower than a finished month. The last seven days of the demo OpenAI data are a deliberate spike (see `watch`).

## Commands

| Command | What it does |
| --- | --- |
| `aoi doctor` | Resolved config, masked keys, capabilities, known gaps |
| `aoi costs [--month YYYY-MM]` | Project total, line-item total, and the gap between them |
| `aoi trend [--months 6]` | Monthly totals per provider and combined, with period-over-period change |
| `aoi usage [--month YYYY-MM]` | OpenAI activity by user; xAI activity by model |
| `aoi keys` | Key inventory: unused, expired, disabled, wildcard or org-wide |
| `aoi audit` | Audit events (`--since`, `--until`, `--actor`, `--project`, `--limit`) |
| `aoi balance` | xAI prepaid balance and postpaid soft limit |
| `aoi members` / `aoi projects` | Directory, enriched with metadata owners and budgets |
| `aoi find-user QUERY` | Members and invites |
| `aoi find-project QUERY` | Projects or the xAI team |
| `aoi show-project-users ID` | Members of one OpenAI project |
| `aoi invite EMAIL --dry-run` | Preview an OpenAI invite. Live sends need a real admin key |
| `aoi watch` | Budget, spike, and stale-invite check for cron |
| `aoi snapshot` / `aoi snapshot-diff` | Save members, projects, keys, and invites, then diff the last two |

Global flags: `--provider openai|xai|all`, `--format table|json|csv|parquet`, `--refresh`, `--config`, `--cache-dir`, `--demo`.

`costs --detail --format csv --out costs.csv` writes one row per daily bucket. Add `--bom` if a spreadsheet needs a UTF-8 BOM. `--format parquet` needs `--out` and the `parquet` extra.

Past months are cached under the cache directory as JSON. The current month is fetched again unless you are reading a snapshot you just wrote. `--refresh` bypasses the cache.

## Cron

`watch` prints one line per check and exits **1** when any line is `ALERT`, **0** when everything is `OK` or `NOTE`, and **2** on configuration errors. Demo mode applies a 350 USD combined budget when you did not set one, so the sample below alerts on purpose.

```bash
AOI_NOW=2026-12-11T12:00:00+00:00 aoi --demo watch
```

```text
NOTE config demo combined budget 350.00 USD applied; pass --budget to override
ALERT budget combined month=2026-12 spent=400.00 limit=350.00
ALERT project_budget openai Atlas research month=2026-12 spent=310.00 limit=200.00
OK project_budget openai Beacon experiments month=2026-12 spent=50.00 limit=80.00
ALERT spike openai window=7d recent=315.00 prior=105.00 ratio=3.00 limit=2.00
OK spike xai window=7d recent=28.00 prior=28.00 ratio=1.00 limit=2.00
ALERT spike combined window=7d recent=343.00 prior=133.00 ratio=2.58 limit=2.00
ALERT pending_invite openai pending invites older than 7d: grace@example.com
NOTE invites xai invites are not exposed by this provider
```

```cron
0 8 * * * aoi watch --budget 500 --spike-ratio 2
```

A spike compares the last N UTC days with the N days before that. It alerts when the ratio is at least `--spike-ratio` and the dollar increase is at least `--spike-min-usd`. There is no alert when the prior window is zero.

`--include-keys` also alerts on expired keys. Wildcard keys are reported by `aoi keys` and are not a cron failure by themselves, because granting `api-key:model:*` is a normal xAI default.

If `AOI_WEBHOOK_URL` or `--webhook-url` is set, an alert posts JSON `{"source":"ai-org-insights","status":"alert","alerts":[...]}`. A failed webhook is a warning on stderr. The exit code still reflects the alerts.

## Provider support

| | OpenAI admin API | xAI Management API |
| --- | --- | --- |
| Cost by day | Yes, USD | Yes, `usd` on `POST /v1/billing/teams/{team_id}/usage` |
| Cost by project | Yes (`project_id`) | No. The team is the only project |
| Cost by user | `group_by=user_id` is documented. Combining it with `project_id` can still return HTTP 400, and this client retries without it | No user dimension |
| Cost by line item / model | `line_item` (a `model` field may also be present) | `description` (product plus model) |
| Cost by API key | `group_by=api_key_id`, dropped on HTTP 400 | `api_key_id`, with a fallback to `api_id` if the server rejects `api_key_id` |
| Usage | Completions: uncached input, cached input, output, requests, by user, project, key, model. `input_tokens` in the API includes cached tokens | `units` by `unit_type` and `description`; `transactions` for requests |
| Members, projects, invites | Users, projects (including archived), project users, and project service accounts. Invites use `created_at`. An admin key cannot create an `owner` invite | No |
| API keys | Project keys and org admin keys. `last_used_at`, `expires_at`, and `status` (`active` or `inactive`) | List, ACLs, expiry, qps/qpm/tpm, disabled. No last-used timestamp |
| Unused keys | `last_used_at` older than `--unused-days` (default 90), ignoring new and disabled keys | Inferred when the key is old and absent from recent usage |
| Over-broad keys | Organization admin keys | ACL `api-key:model:*`, `api-key:endpoint:*`, or any `:*` |
| Audit log | `GET /v1/organization/audit_logs` | `GET /audit/teams/{teamId}/events`, newest first (`orderBy=TIME_DESCENDING`) |
| Prepaid balance | Not on this API | `GET /v1/billing/teams/{team_id}/prepaid/balance` |
| Spend limit | Not on this API | Postpaid soft limit, USD cents |

Amounts are summed as USD floats for reporting. `aoi costs` compares the project-grouped total with a separate line-item total; a positive difference is spend that grouping left out. Neither figure is an invoice match.

The OpenAI rows were checked against the current Administration reference. `platform.openai.com/docs/api-reference` now opens the API overview; the endpoint schemas are at [developers.openai.com](https://developers.openai.com/api/reference/resources/admin/). Authentication is `Authorization: Bearer` with an admin key. `OpenAI-Organization` selects the organization when a credential can see more than one. These routes publish no separate quota; HTTP 429 uses the platform rate-limit headers, and the client retries those.

### xAI details that are easy to get wrong

Checked against the Management API guide and the REST reference (billing, accounts, audit):

- Base URL is `https://management-api.x.ai`. Authorize with `Authorization: Bearer`. The management key is separate from an inference key.
- Billing routes live under `/v1/billing/...`. Key routes live under `/auth/...`. Audit routes live under `/audit/...`. Those last two are not under `/v1`.
- Usage is `POST /v1/billing/teams/{team_id}/usage` with `analyticsRequest.timeRange` (`YYYY-MM-DD HH:MM:SS`, timezone `Etc/GMT`, end exclusive), `timeUnit: TIME_UNIT_DAY`, and `values[].aggregation: AGGREGATION_SUM`.
- Value names used here: `usd` (cost), `units` (tokens or other units), `transactions` (requests). `items` is documented and not queried in v0.1.
- The billing reference lists group-by fields `unit_type`, `description`, `api_id`, and `product`. The usage-explorer page, and a live team, use `api_key_id`. This client sends `api_key_id` and, on HTTP 400, retries with `api_id`.
- `Prompt text tokens` are uncached input. Cached input is `Cached prompt text tokens`. Completion and reasoning tokens are kept separate. Token totals are **not** added to OpenAI token totals; the combined report is dollars.
- `limitReached: true` means the response was truncated. The CLI keeps the rows and prints a note.
- Prepaid `total.val` is a string of USD cents. Published examples show a purchase and the remaining balance as **negative** cents (`"-1000"` is a $10 credit). This tool reports that as a positive remaining balance. Postpaid spending limits use **positive** cents (`"20000"` is $200).
- Key list responses mix `aclStrings` and `acl_strings`, and `disabled` may be a boolean or the string `"false"`. Both are accepted. Pagination uses `paginationToken` until it is absent.
- There is no team-member or invite endpoint. `aoi members` says so instead of inventing a directory. Audit events do include a user id and email when the API sends them.

## Development

```bash
pip install -e ".[dev]"
ruff check src tests
pytest
```

GitHub Actions runs that on Python 3.10 and 3.12. Tests mock HTTP for both providers and exercise the CLI in `--demo`.

## License

MIT. See [LICENSE](LICENSE).
