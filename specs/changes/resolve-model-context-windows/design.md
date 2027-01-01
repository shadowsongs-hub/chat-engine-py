# Design: report the model context window for agy, opencode and codex chat turns

## Context

All references are at `origin/main` @ `02b9ba3`.

- `TurnUsage.context_window` (`src/chat_engine/events.py:212`) is sent as `usage.contextWindow`
  on `done`. The consuming app computes the meter as `contextTokens / contextWindow` and shows
  nothing when either is null.
- Claude Code fills it from the result line's `modelUsage` through
  `claude_stream.context_window` (`src/chat_engine/harnesses/claude_stream.py:147`, used at
  line 368).
- agy: `AgyChatParser.model` is set from the `init` line (`agy.py:524`), and `_turn_usage`
  (`agy.py:597`) builds `TurnUsage` with `context_tokens` only. `_add_usage` (`agy.py:586`) sets
  `context_tokens = input_tokens + cache_read` for the last reply.
- opencode: `OpencodeChatParser.model` is the `-m` value the harness built (`opencode.py:256`,
  `:533`), in the form `<providerID>/<modelID>` with an optional `#<variant>` suffix
  (`_model_arg`, `opencode.py:172`; `probers.parse_api_models`, `probers.py:407`).
- codex: `CodexChatParser.model` is the slug the turn asked for, or `""` (`codex.py:337`).
  `turn_usage` (`codex.py:374`) sets `context_tokens=None`.
- `pricing.py` already keys prices by normalized model id: `_DATE_SUFFIX = re.compile(r"-\d{8}$")`
  (`pricing.py:15`) and per-harness tables (`PRICES`, `CODEX_PRICES`).
- `split_agy_effort` (`agy_usage.py:39`) strips a trailing `-<effort>` when the suffix is in
  `EFFORT_LEVELS`.
- agy model ids, read live with `agy models` during recon: `gemini-4-neon-{low,medium,high,xhigh}`,
  `gemini-4-carbon-*`, `gemini-helium-*`, `gemini-4-hydrogen-*`, `gemini-pro-orchestrator`,
  `gemini-pro-orchestrator-neon`, `claude-opus-5-5-*`, `claude-sonnet-5-5-*`.

### Vendor sources (read 2027-01-01)

| Source | What it says |
|---|---|
| https://antigravity.google/docs/models | Gemini Neon and Gemini Helium: "Context window: Up to 512K tokens." No window for Carbon, Hydrogen, Orchestrator, Claude Opus 5.5 or Claude Sonnet 5.5. |
| https://learn.chatgpt.com/docs/models (Codex) | "Default context in Codex": GPT-6.3 Astra 272,000 tokens; GPT-6.2 Sol 500,000 tokens. No value for GPT-6.1 Terra or GPT-6 Luna. `model_context_window` in `config.toml` can raise Astra or Sol up to 872,000. |
| https://platform.claude.com/docs/en/about-claude/models/overview | claude-opus-5-6, claude-sonnet-5-6, claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5: 1M tokens. |
| https://developers.openai.com/api/docs/models/<slug> | gpt-6.3-astra, gpt-6.2-sol, gpt-6.1-terra, gpt-6-luna: context window 1,050,000 (max input 922,000). |
| `opencode api GET /api/model` (live, recon) | `opencode-go/gpt-6-luna` `limit.context` 1050000; `opencode-go/claude-haiku-5-5` `limit.context` 1000000. This matches the vendor API values. |

## Goals / Non-Goals

Goals:

- The `done` usage of agy, opencode and codex turns carries the window of a catalogued model.
- One exported resolver that a consuming app can reuse for the same ids.
- An unknown model, an unknown harness or an empty model gives None, never a guess.

Non-Goals:

- Changing the Claude Code window source: `modelUsage` stays authoritative there.
- Reading opencode's runtime catalog or Codex's `config.toml` at turn time.
- Filling codex `context_tokens`.
- Changing agy `context_tokens` (it stays `input + cache_read`).

## Decisions

### D1 [planner-decided, H3] The resolver's name, module, signature and export

`src/chat_engine/harnesses/context_windows.py` holds:

```python
def context_window_for_model(model: str | None, *, harness: str) -> int | None:
    """The documented context window of *model* under *harness*, or None."""
```

`harness` takes the registry names (`AGY_HARNESS`, `OPENCODE_HARNESS`, `CODEX_HARNESS`). The
per-harness catalogs are module-level `dict[str, int]` constants (`AGY_CONTEXT_WINDOWS`,
`OPENCODE_CONTEXT_WINDOWS`, `CODEX_CONTEXT_WINDOWS`), in the style of `PRICES` and
`CODEX_PRICES`. `chat_engine.harnesses` exports `context_window_for_model` and adds it to
`__all__`. The catalogs are not exported from the package; they stay importable from the module.

Rejected:

- Put it in `pricing.py`: that module is about cost, and its docstring is design D11 on prices.
  A sibling module keeps each file about one thing.
- Name it `context_window` to match `claude_stream.context_window`: that name already means
  "read from `modelUsage`", and a second meaning under the same name would confuse a reader.
- Export the catalogs too: no consumer needs them, and the function is the smaller contract.

### D2 [planner-decided, H3] One catalog per harness, not one flat catalog

The same model id has a different window under different harnesses:

- `gemini-4-neon` is "up to 512K" in Antigravity and 1M on the Gemini API.
- `gpt-6.3-astra` is 272,000 by default in Codex and 1,050,000 on the OpenAI API, which is what
  an opencode `openai/` provider serves.

The meter should show the window of the running harness, because that harness compacts or fails
at its own limit. So the lookup takes the harness. A harness with no catalog (including
`claude-code`) gives None.

Rejected:

- One flat catalog keyed by model id (the ticket's wording): it must pick one value for
  `gpt-6.3-astra` and for `gemini-4-neon`, so one harness would be wrong by 2x to 4x.
- One function per harness (`agy_context_window`, ...): three exports for one idea. A keyword
  argument is the smaller public surface.

### D3 [planner-decided, H3] agy values: only the Gemini models Antigravity documents

`AGY_CONTEXT_WINDOWS = {"gemini-4-neon": 512_000, "gemini-helium": 512_000}`.

Antigravity documents a window only for Neon and Helium ("Up to 512K tokens"). Carbon, Hydrogen,
the two Orchestrator ids and the Claude models under agy have no Antigravity value, so they give
None. This follows the ticket's rule that unknown models stay None.

Rejected:

- 512,000 for every Gemini model (a literal reading of "Antigravity Gemini models 512_000"):
  Antigravity does not say so for Carbon or Hydrogen, and both have a 1M-class window on the
  Gemini API. A wrong number is worse than no meter.
- 1,000,000 for the Claude models under agy (the Anthropic API value): Antigravity caps Gemini
  below the API value without explanation and may cap Claude too. No source, so None.
- A window for the Orchestrator ids: Antigravity describes them as a planner paired with an
  executor, not one model with one window.

### D4 [planner-decided, H3] codex values: the Codex default context, not the API window

`CODEX_CONTEXT_WINDOWS = {"gpt-6.3-astra": 272_000, "gpt-6.2-sol": 500_000}`.

These are the "Default context in Codex" values. Terra and Luna have no Codex default on the
page, so they give None. A user's `model_context_window` override in `config.toml` is not read
(R1).

Rejected:

- The API window 1,050,000 for all four slugs: Codex does not run Astra or Sol at that size by
  default, so the meter would read about a quarter of the real fill.
- 1,050,000 for Terra and Luna as a fallback: no Codex source, and the two known Codex defaults
  are far below the API value.
- Read `model_context_window` from `config.toml`: the parser has no config access, and the ticket
  asks for a catalog. Left for a later change.

### D5 [planner-decided, H3] opencode values: the vendor API windows

opencode calls the vendor API through its provider, so its windows are the API values. The live
opencode catalog agrees for the two models it lists (Context table).

```python
OPENCODE_CONTEXT_WINDOWS = {
    "claude-opus-5-6": 1_000_000,
    "claude-sonnet-5-6": 1_000_000,
    "claude-opus-5-5": 1_000_000,
    "claude-sonnet-5-5": 1_000_000,
    "claude-haiku-5-5": 1_000_000,
    "gpt-6.3-astra": 1_050_000,
    "gpt-6.2-sol": 1_050_000,
    "gpt-6.1-terra": 1_050_000,
    "gpt-6-luna": 1_050_000,
}
```

The Claude ids are the ones `PRICES` lists. Gemini ids are left out: the ticket names Gemini only
for Antigravity, and the API page gives "1M" without an exact token count for most of them.

Rejected:

- Read `limit.context` from `opencode api GET /api/model` at turn time: it covers every provider
  model, but it needs a subprocess or server call in the parser path and a cache. The ticket asks
  for a static catalog. Left for a later change if the catalog proves too narrow.
- `1_048_576` for the Claude models: the Anthropic page says 1M, and opencode reports 1000000.

### D6 Normalization (A1, per the triage note: follows `pricing.py`'s date-suffix pattern)

`context_window_for_model` normalizes the id in this order, then looks it up in the harness's
catalog:

1. None or `""` gives None.
2. Drop a `#<variant>` suffix (`str.partition("#")[0]`), the form `_model_arg` builds.
3. Keep the part after the last `/` (`str.rpartition("/")[2]`), which drops the opencode
   `<providerID>/` prefix.
4. Drop an agy effort suffix with `split_agy_effort(...)[0]`.
5. Drop a `-YYYYMMDD` suffix with `pricing._DATE_SUFFIX`, as `call_cost` does.

The steps apply to every harness. They cannot turn a catalogued id into another catalogued id:
no catalog key ends in an effort level or a date, and no key holds `/` or `#`.

### D7 Parser wiring (A1, the pattern of `codex_turn_cost(self.model, usage)` at `codex.py:385`)

- `AgyChatParser._turn_usage` passes
  `context_window=context_window_for_model(self.model, harness=AGY_HARNESS)`.
- `OpencodeChatParser.turn_usage` passes
  `context_window=context_window_for_model(self.model, harness=OPENCODE_HARNESS)`.
- `CodexChatParser.turn_usage` passes
  `context_window=context_window_for_model(self.model, harness=CODEX_HARNESS)`.

Each parser already imports its harness constant from `registry`. The window is set whenever
`turn_usage` returns a `TurnUsage`, including a codex turn whose `context_tokens` is None: the
window is a fact about the model. `claude_stream.py` is not changed.

## Risks

- R1: A Codex user who sets `model_context_window` sees the meter against the default (272,000 or
  500,000). The meter is then off, but it is no worse than today's missing meter.
- R2: Catalogs go stale. A new or renamed model gives None (no meter), not a wrong value. Each
  catalog comment names its source URL and read date so the next update is quick.
- R3: An opencode provider that serves a Claude or GPT model with a smaller window (for example a
  proxy provider) gets the API value, so the meter reads low. This is accepted: the provider
  prefix is dropped by design, and the ticket names provider-prefix normalization.
- R4: The consuming app stores `context_window` per chat. The first turn after deploy fills it
  for agy, opencode and codex chats. This needs no migration, because the column is already
  nullable and written on every turn.

## Reuse

- `pricing._DATE_SUFFIX` (`pricing.py:15`): reused as is by import, so both modules strip the
  same date form (`per agent-practices DR3`, a minor reuse inside one repository). It is not
  moved: moving it would touch `pricing.py` for no gain.
- `split_agy_effort` (`agy_usage.py:39`): reused as is. `agy_usage` imports only `base`, so
  `context_windows` loads no driver.
- Registry names `AGY_HARNESS`, `OPENCODE_HARNESS`, `CODEX_HARNESS` (`registry.py:11-13`): reused
  as the `harness` keys. `registry` imports only `base`, so there is no import cycle.
- `PRICES` / `CODEX_PRICES` table style: copied for the catalogs (module-level dicts with a
  source comment).
- `claude_stream.context_window` (`claude_stream.py:147`): left as is. It reads the CLI's own
  value, which is better than a catalog for Claude Code.
- `TurnUsage.context_window` and its wire field `contextWindow`: reused as is. No contract change.
- Searched for an existing window catalog: `git grep -n -i "context_window\|contextWindow\|window"
  origin/main -- src` finds only the `TurnUsage` field, `claude_stream.context_window` and the
  agy/codex quota windows (`QuotaWindowSnapshot`, a different idea).
- The consuming app (agentic-conductor) has no window catalog to reuse. Its agy design notes
  `context_window = None` (`openspec/changes/agy-chat-driver/design.md:277`).

## Sibling ticket

HARN-5182 (unstarted) changes `chat_engine.contract.project()` previews. It does not read or
change `TurnUsage`, the parsers' usage or the pricing module, so it does not overlap (no
`add_blocked_by`).

## Tests

Unit tests only. No integration test: the behaviour is a pure lookup plus one field in each
parser's `TurnUsage`, which the parser unit tests observe directly.
