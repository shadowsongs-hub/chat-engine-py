## Context

Verified on `origin/main` @ `4532161` (chat-engine-py):

- `src/chat_engine/harnesses/probers.py` defines `GO_PROVIDER = "opencode-go"`.
  `OpencodeProber.login()` runs `[binary, "models", "--standalone"]` and passes only when a
  line starts with `opencode-go/`. `OpencodeProber.models()` runs
  `[binary, "api", "GET", "/api/model"]` and returns `parse_api_models(stdout) or None`.
  `parse_api_models()` keeps only rows with `providerID == GO_PROVIDER`.
- `tests/unit/test_probers.py` covers the login cases `opencode-in` and `opencode-out` in the
  parametrized `test_each_prober_maps_login_output`, and the model parse in
  `test_the_opencode_models_carry_their_variants_as_efforts` and
  `test_a_malformed_model_list_gives_none_or_no_models`.

Verified on agentic-conductor `origin/main` @ `68d7e3268`:
`src/conductor/chatengine/coding_harnesses.py` imports and re-exports `GO_PROVIDER` and
`parse_api_models`; `src/conductor/chatengine/opencode_launch.py:112` calls
`parse_api_models()` for the launch model list.

Verified by running opencode on the planning host. **The host has opencode v2.5.0, not
v2.5.1** (R1). Connected provider on that host: `opencode-go` only.

- `opencode auth list --format json` (and with `--standalone`) prints, exit 0:
  `[{"id": "opencode-go", "name": "OpenCode Go", "connections": [{"type": "credential",
  "id": "cred_…", "label": "OpenCode Go", "method": "key"}]}]`.
  The free built-in provider `opencode` is not listed.
- The same command with an empty `HOME` and `XDG_*` dirs prints `[]`, exit 0. The default
  format prints `No authenticated integrations`, exit 0.
- `opencode api GET /api/model` returns `{"location": …, "data": [43 rows]}`: 31 rows with
  `providerID` `opencode-go` and 12 with `providerID` `opencode`. Every `opencode` row has
  `settings.apiKey == "public"` and zero cost. No `opencode-go` row has `settings.apiKey`.
  `opencode-go` also lists a free model (`muse-ember-1.1-free`) that goes through the Go
  key; it has no `apiKey: "public"`.
- `opencode api GET /api/provider` lists `opencode-go` (`activation: auto`) and `opencode`
  (`activation: enabled`, `settings.apiKey: "public"`).

## Goals / Non-Goals

**Goals:**
- `parse_api_models()` returns every connected provider's models as
  `<providerID>/<modelID>` with variants as efforts.
- `OpencodeProber.login()` is `logged_in` when at least one authenticated provider is
  connected, `logged_out` otherwise; the free `opencode/*` models alone do not count.
- `opencode-go/*` ids and the `GO_PROVIDER` export are unchanged.

**Non-Goals:**
- No change to the opencode chat driver (`harnesses/opencode.py`): it already passes the
  model id through to `opencode run -m`.
- No change in agentic-conductor. Its HARN-3661 child bumps the pin and consumes this.
- No per-provider login state. The probe answers one flag for the harness, as today.

## Decisions

**D1 Login reads `opencode auth list --standalone --format json`** (A3, verified by running
opencode v2.5.0, see Context). `logged_in` when the output is a JSON list with at least one
object whose `connections` is a non-empty list. `logged_out` (reason
`no OpenCode provider is connected`) when the list is empty or no entry has a connection.
`probe_failed` when the run returns `None`, exits non-zero, or prints something that is not a
JSON list. `--standalone` copies the current login probe, which also runs a private server
so the probe does not depend on the background service.
Rejected: keep `opencode models --standalone` and pass on any line that does not start with
`opencode/`. It infers auth from a model list and would count a provider that lists models
without a credential. `auth list` states the credential directly.

**D2 [planner-decided, H3] The free built-in models are dropped by `settings.apiKey ==
"public"`, not by provider id.** `parse_api_models()` skips a row whose `settings` is a dict
with `apiKey == "public"`. Every other row with a string `providerID` and a non-empty string
`modelID` is kept, as `<providerID>/<modelID>`, in payload order. This keeps the existing
prober pattern (the probe lists only models of connected providers, per the ticket's A1/A5
note) and matches the login rule in D1: models that need no credential are not "connected".
Rejected: skip `providerID == "opencode"`. A user with a paid OpenCode Zen key also uses the
`opencode` provider id, and that filter would drop paid models. Rejected: cross-filter
`/api/model` rows by the ids in `opencode auth list`. It makes `models()` run two commands,
and an integration id need not equal a `providerID` (`/api/provider` carries a separate
`integrationID`), so it can drop real models.

**D3 Keep `GO_PROVIDER`** (A, evidence: agentic-conductor `coding_harnesses.py:12` imports it
at `68d7e3268`). It stays a module constant with its docstring changed to say it is the
OpenCode Go provider id; this module no longer filters on it.

**D4 Tests extend the existing ones** (per the planner rule "unit tests, few of them").
Replace the two opencode login params with `auth list` JSON cases and add params for the free
case. Turn the model test into a parametrized test over the four payload shapes. No new test
file, no integration test.

## Reuse

- `parse_api_models()`, `OpencodeProber`, `ProbeOutcome`, `HarnessModel` and the `_run` /
  `_none` fakes in `tests/unit/test_probers.py`: extended in place.
- `ClaudeProber.login()` already parses a JSON login answer with the same `probe_failed`
  mapping; D1 copies that shape. Minor in-repo reuse, A2 per agent-practices DR3.
- Searched `git grep -n "auth list\|apiKey\|providerID\|GO_PROVIDER" origin/main -- src`:
  no other parser of `auth list` or of provider ids exists. Nothing else to extend.

## Risks / Trade-offs

- **R1** The ticket names opencode v2.5.1; the planning host runs v2.5.0. The `auth list`
  JSON shape and the `apiKey: "public"` marker are verified on v2.5.0 only -> the build runs
  `opencode --version` and the two commands in Context on its host; if the shape differs on
  v2.5.1 it adjusts the parser to the observed shape and records the output in the PR body.
- **R2** A provider that `auth list` shows as connected may list no models in `/api/model`,
  or the reverse (a provider configured with an API key in `opencode.json` only, not in the
  credential store) -> `models()` reads `/api/model` independently, so its models still show;
  only `login()` could read `logged_out`. Accepted: the ticket asks for the auth signal, and
  the conductor treats login and models as separate facts.
- **R3** Consumers see more models after the pin bump (`opencode_launch.py` launch list
  included) -> intended by HARN-3661; ids of `opencode-go` stay the same, so saved choices
  keep working.
