## Why

`OpencodeProber` knows only the OpenCode Go subscription. `GO_PROVIDER = "opencode-go"` gates
both probes: `login()` is `logged_in` only when `opencode models --standalone` lists an
`opencode-go/` model, and `parse_api_models()` drops every row of `opencode api GET /api/model`
whose `providerID` is not `opencode-go`. A host that has another provider connected, such as
`google-ai-plan` (gemini-4-hydrogen, gemini-4-neon, gemini-4-carbon, gemini-3.5-flash-lite,
gemini-flash-lite-latest), never shows those models to the host harness. HARN-3661 (opencode
multi-provider support in the console) needs them, and its agentic-conductor child consumes
this change from the next chat-engine-py release.

## What Changes

- `parse_api_models()` returns the models of every connected provider in
  `opencode api GET /api/model`. Each id is `<providerID>/<modelID>`, the form
  `opencode run -m` takes. Variants stay efforts.
- `parse_api_models()` drops the unauthenticated built-in free models: rows whose
  `settings.apiKey` is `"public"` (design D2).
- `OpencodeProber.login()` reads `opencode auth list --standalone --format json`. It is
  `logged_in` when at least one integration has a connection, and `logged_out` when none has.
  A non-zero exit, no answer, or output that is not a JSON list is `probe_failed` (design D1).
- `opencode-go/*` ids are unchanged. `GO_PROVIDER` stays exported (design D3).
- Unit tests cover a multi-provider payload, a free-only payload, an empty catalog and a
  non-zero exit, for both probes.

## Impact

- Code: `src/chat_engine/harnesses/probers.py`, `tests/unit/test_probers.py`.
- Public API: names and signatures are unchanged. Behaviour of `parse_api_models()` and
  `OpencodeProber.login()` widens. agentic-conductor imports both names
  (`src/conductor/chatengine/coding_harnesses.py`, and `opencode_launch.py` calls
  `parse_api_models()` for its launch model list), so after the conductor bumps its pin its
  opencode model list includes the other connected providers. That is the intent of HARN-3661.
- Release: a `feat:` commit, so release-please puts it in the next minor release. No ops work.
