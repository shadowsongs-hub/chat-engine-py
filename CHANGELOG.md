# Changelog

## [0.2.7](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.2.6...chat-engine-py-v0.2.7) (2027-01-01)


### Features

* **harnesses:** add zero-token quota probes for agy and codex (HARN-5435) ([02b9ba3](https://github.com/shadowsongs-hub/chat-engine-py/commit/02b9ba3803b0fdd531bdf6d796d8ce4768382135))
* **harnesses:** add zero-token quota probes for agy and codex (HARN-5435) ([0a1fe94](https://github.com/shadowsongs-hub/chat-engine-py/commit/0a1fe94efeb0be16f702f40a57263a699a180f80))
* **harnesses:** report model context window for agy, opencode and codex turns (HARN-5474) ([23b30e9](https://github.com/shadowsongs-hub/chat-engine-py/commit/23b30e92e27ed0ee20cf4fa2df1f130abe9063a2))
* **harnesses:** report model context window for agy, opencode and codex turns (HARN-5474) ([0bdc585](https://github.com/shadowsongs-hub/chat-engine-py/commit/0bdc5852b13af22c7edf516529b2727d1398eedf))


### Bug Fixes

* **harnesses:** stop codex on initialize error and keep agy windows with unconvertible reset (HARN-5435) ([dffa41c](https://github.com/shadowsongs-hub/chat-engine-py/commit/dffa41c6190eedbd218c7012e6bdef8f2c47e053))
* report claude logged-out when auth status exits non-zero ([73f72bb](https://github.com/shadowsongs-hub/chat-engine-py/commit/73f72bb046fb618918185f1ef86380dbc4d3e1cd))
* report claude logged-out when auth status exits non-zero (HARN-5339) ([fa5e141](https://github.com/shadowsongs-hub/chat-engine-py/commit/fa5e141c30aa0691e0bcbc292abcd863c37c9d66))


### Documentation

* **specs:** plan model context windows for agy, opencode and codex turns ([5d2cdfd](https://github.com/shadowsongs-hub/chat-engine-py/commit/5d2cdfd28360a1c3ca5a5a48db46256bf6ed5289))
* **specs:** plan zero-token quota probes for agy and codex (HARN-5435) ([38c2cef](https://github.com/shadowsongs-hub/chat-engine-py/commit/38c2cef76418dc1e7f1cffda792e7375f49638de))

## [0.2.6](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.2.5...chat-engine-py-v0.2.6) (2026-12-25)


### Features

* **claude-stream:** keep per-part transcript times and opt-in result previews ([99793e9](https://github.com/shadowsongs-hub/chat-engine-py/commit/99793e91303d14698c160371df2b90da6ecb40e5))
* **claude-stream:** keep per-part transcript times and opt-in result previews (HARN-4626) ([0cbf384](https://github.com/shadowsongs-hub/chat-engine-py/commit/0cbf384b56c9120a82aaed95ddb366a6aa093413))


### Documentation

* **specs:** plan per-part transcript times and result previews (HARN-4626) ([b57b9a1](https://github.com/shadowsongs-hub/chat-engine-py/commit/b57b9a1eefe0c26d566648a0c14c89530ae39a7e))

## [0.2.5](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.2.4...chat-engine-py-v0.2.5) (2026-12-22)


### Features

* **harnesses:** price claude 5-6 models and offer versioned IDs (HARN-4429) ([7994e25](https://github.com/shadowsongs-hub/chat-engine-py/commit/7994e25d5d93e0288c6fe63d7450e6fdd6023e41))
* **harnesses:** price claude 5-6 models and offer versioned IDs (HARN-4429) ([fce45d5](https://github.com/shadowsongs-hub/chat-engine-py/commit/fce45d57216c015d6117c7265ace94c7ae0fe42b))


### Bug Fixes

* **codex:** treat status-less tool_call results as non-error ([d850a00](https://github.com/shadowsongs-hub/chat-engine-py/commit/d850a0046c1ecfe34e6fc62826e3500f9f0db600))
* **codex:** treat status-less tool_call results as non-error ([4ebecd9](https://github.com/shadowsongs-hub/chat-engine-py/commit/4ebecd9c0efbe76e514052059a0dd8f42c047c97))


### Documentation

* **specs:** plan pricing and versioned IDs for Claude 5-6 models ([e0aee29](https://github.com/shadowsongs-hub/chat-engine-py/commit/e0aee291d79b55d4d8b1e08b5408e9b1a28050c4))

## [0.2.4](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.2.3...chat-engine-py-v0.2.4) (2026-12-20)


### Bug Fixes

* **codex:** place --add-dir before resume &lt;session_id&gt; ([1ffb255](https://github.com/shadowsongs-hub/chat-engine-py/commit/1ffb255f4323b92b2e1c452db71175c36d96b1d7))
* **codex:** place --add-dir before resume &lt;session_id&gt; ([26923d4](https://github.com/shadowsongs-hub/chat-engine-py/commit/26923d4c09b86526de01cdece5bfc82dae671428))

## [0.2.3](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.2.2...chat-engine-py-v0.2.3) (2026-12-20)


### Features

* **harnesses:** add codex chat harness, prober and pricing ([ebc8274](https://github.com/shadowsongs-hub/chat-engine-py/commit/ebc8274b3586d0c303a292f9bf8b01fd33430004))
* **harnesses:** add codex chat harness, prober and pricing ([5d7d1ec](https://github.com/shadowsongs-hub/chat-engine-py/commit/5d7d1ece4429506016218b6a2a6920c265b52e17))


### Documentation

* scrub private references from AGENTS.md (HARN-4243) ([86028a2](https://github.com/shadowsongs-hub/chat-engine-py/commit/86028a2cccc393dc580394ac54a560e8e49f1b09))
* **specs:** plan add-codex-chat-harness (HARN-4336) ([54ded6f](https://github.com/shadowsongs-hub/chat-engine-py/commit/54ded6fb01e10f6e63f2c7ab7659abf2259495e1))
* **specs:** plan adopt-public-npm-and-repo-guards (HARN-4243) ([72fd32a](https://github.com/shadowsongs-hub/chat-engine-py/commit/72fd32a295b2af5d0bf7b2e9ca2702a7a0ae1fdd))
* **specs:** tick verify tasks for adopt-public-npm-and-repo-guards (HARN-4243) ([971674e](https://github.com/shadowsongs-hub/chat-engine-py/commit/971674e633330ddd24774e14da5c913e6f36b374))

## [0.2.2](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.2.1...chat-engine-py-v0.2.2) (2026-12-15)


### Features

* **chat-engine:** propagate structured DriverFailure on terminal events and EndedTurn ([ddc9fe1](https://github.com/shadowsongs-hub/chat-engine-py/commit/ddc9fe19e7305b4dc12793a748d44e4799da4e99))
* **chat-engine:** propagate structured DriverFailure on terminal events and EndedTurn (HARN-4014) ([34d784a](https://github.com/shadowsongs-hub/chat-engine-py/commit/34d784ac89d30a3460a5ef56b8930dee2d12e3ea))
* **harnesses:** add FailureKind.UPSTREAM_UNAVAILABLE ([2de2120](https://github.com/shadowsongs-hub/chat-engine-py/commit/2de212094833e19eecfc03e2eee51a0103e061a1))
* **harnesses:** add FailureKind.UPSTREAM_UNAVAILABLE (HARN-3909) ([5741f38](https://github.com/shadowsongs-hub/chat-engine-py/commit/5741f38338fe072acf7333b9257bd162251f0f32))


### Documentation

* **specs:** plan add-upstream-unavailable-failure-kind (HARN-3909) ([cb8b843](https://github.com/shadowsongs-hub/chat-engine-py/commit/cb8b8439c663b8d8618b96005c97d0f04330f468))
* **specs:** plan propagate-driver-failure-on-terminal (HARN-4014) ([c663d37](https://github.com/shadowsongs-hub/chat-engine-py/commit/c663d37bead22f95d79cfde1e4d4853b455b12bf))
* **specs:** plan remove-conductor-review-workflow (HARN-3641) ([21eace7](https://github.com/shadowsongs-hub/chat-engine-py/commit/21eace789acde1ce487ad460662bce0908809153))

## [0.2.1](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.2.0...chat-engine-py-v0.2.1) (2026-12-13)


### Features

* **probers:** report hashed account keys from claude and opencode probers ([16dafc2](https://github.com/shadowsongs-hub/chat-engine-py/commit/16dafc242b6cd73364146ad80caf0be1db3d290e))
* **probers:** report hashed account keys from claude and opencode probers (HARN-3867) ([6898042](https://github.com/shadowsongs-hub/chat-engine-py/commit/689804295694bde0a4a17956d620b68ba0e7f81c))


### Documentation

* **specs:** plan report-probe-account-keys (HARN-3867) ([f7b5dd6](https://github.com/shadowsongs-hub/chat-engine-py/commit/f7b5dd6c9d6bb8e29f875a859897b2b64852ec77))

## [0.2.0](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.1.0...chat-engine-py-v0.2.0) (2026-12-12)


### Features

* Add opencode interactive ChatHarness driver to chat-engine-py and verify on OpenCode Go (0.2.0) (HARN-3468 roll-up 1) ([10ad996](https://github.com/shadowsongs-hub/chat-engine-py/commit/10ad996d5c10c1ca8e2b011fa81dbe0cb0b3fb82))
* **harnesses:** add opencode chat harness (HARN-3556) ([344401b](https://github.com/shadowsongs-hub/chat-engine-py/commit/344401bd6db84d1cb92a5b4c33f41a2264ec0b70))
* **harnesses:** add opencode chat harness (HARN-3556) ([c519cac](https://github.com/shadowsongs-hub/chat-engine-py/commit/c519cac2b87a448c4983196beab0411e2479e9bc))
* **harnesses:** discover every connected OpenCode provider (HARN-3663) ([9e12a95](https://github.com/shadowsongs-hub/chat-engine-py/commit/9e12a959befc03bc834ab53ac9b1d8114f83be64))
* **harnesses:** discover every connected OpenCode provider (HARN-3663) ([26ea77c](https://github.com/shadowsongs-hub/chat-engine-py/commit/26ea77ce305aadadbc8458847006863ee9f6c774))
* **harnesses:** report opencode logged_in when paid models are listed ([fcf9eff](https://github.com/shadowsongs-hub/chat-engine-py/commit/fcf9eff7b0ef8ea9653d7b4e25a0aff14fed3dd6))
* **harnesses:** report opencode logged_in when paid models are listed (HARN-3773) ([7b92a32](https://github.com/shadowsongs-hub/chat-engine-py/commit/7b92a329d02da243d1d4b56da3265c0ccb1cbda5))


### Bug Fixes

* **ci,pkg:** require PYPI_PUBLISH_ENABLED on dispatch, drop PEP 639 redundant classifier, ignore npm scripts ([d148f22](https://github.com/shadowsongs-hub/chat-engine-py/commit/d148f22dcc2e43b14c64333f2cb68a37ce060b7a))
* **ci:** gate release workflow_dispatch to main and enable skip-existing ([569980d](https://github.com/shadowsongs-hub/chat-engine-py/commit/569980d977e32a5d46b96b7ca2b8bb682281cdbd))
* **ci:** run CI on pull requests targeting any branch ([3b63d64](https://github.com/shadowsongs-hub/chat-engine-py/commit/3b63d64fbb696aa3a75a0f9de82b3015ff388749))
* **ci:** run CI on pull requests targeting any branch (including consolidation/*) ([cc4f682](https://github.com/shadowsongs-hub/chat-engine-py/commit/cc4f682a6b0fee2c26b853f7fe8f7b38f71d0393))
* **opencode:** emit one terminal event and flag a resume that lands on another session ([143531c](https://github.com/shadowsongs-hub/chat-engine-py/commit/143531c90d9364d994b7a58c219f96b368c54169))
* **opencode:** end every non-tool step with a DoneEvent; one argv record per workspace (HARN-3468) ([060c3b4](https://github.com/shadowsongs-hub/chat-engine-py/commit/060c3b4292784e3ce3631d480baaaaaa994757be))
* **opencode:** halt the child on a session mismatch via the surface check ([fecaa3d](https://github.com/shadowsongs-hub/chat-engine-py/commit/fecaa3db0ca958a5ea76589aa7d338f0ec7ae9a6))
* **opencode:** pair each turn's argv record with its own parse (HARN-3468) ([4496dd2](https://github.com/shadowsongs-hub/chat-engine-py/commit/4496dd22bbd1bbe3147acdf9a33ab69038322724))


### Documentation

* **openspec:** plan add-opencode-chat-harness (HARN-3556) ([fc3597d](https://github.com/shadowsongs-hub/chat-engine-py/commit/fc3597da4096b1a7692ddfb3a0c136b8ddfb0750))
* **openspec:** plan discover-opencode-connected-providers (HARN-3663) ([a7277c2](https://github.com/shadowsongs-hub/chat-engine-py/commit/a7277c262da4135d0b04c6dc1bf4fb9e6fdb55f3))
* **openspec:** plan force-release-0-2-0 (HARN-3612) ([078b6ff](https://github.com/shadowsongs-hub/chat-engine-py/commit/078b6ff4c4b4e3dc2307b88633c48dcb7cc2b9db))
* **openspec:** tick task 3.1 for HARN-3663 ([528266e](https://github.com/shadowsongs-hub/chat-engine-py/commit/528266e0a8f9b6d99f5b26e500523036cc997b5d))
* **specs:** plan opencode login from paid provider models (HARN-3773) ([50a5683](https://github.com/shadowsongs-hub/chat-engine-py/commit/50a568377d79570a013d5297a28c4f145d6a3cdd))


### Miscellaneous Chores

* release 0.2.0 ([61df54a](https://github.com/shadowsongs-hub/chat-engine-py/commit/61df54ae60c85c5f809a491a5d4260f0feccff7a))

## [0.1.0](https://github.com/shadowsongs-hub/chat-engine-py/compare/chat-engine-py-v0.0.1...chat-engine-py-v0.1.0) (2026-12-09)


### Features

* **chat:** add contract projection and attachment rules (HARN-3470) ([2fb330a](https://github.com/shadowsongs-hub/chat-engine-py/commit/2fb330a4a94cc08ef9322de677fcda549d155cfa))
* **chat:** add optional FastAPI send helpers (HARN-3470) ([504fcd7](https://github.com/shadowsongs-hub/chat-engine-py/commit/504fcd7ba693edd095d9c50a619192862aca4928))
* **chat:** add wire events and the tool-event enricher hook (HARN-3470) ([3bf712c](https://github.com/shadowsongs-hub/chat-engine-py/commit/3bf712c3c9a4d3905e44ce672ce23f3a109d37f0))
* **chat:** extract Layer 1 wire contract into chat-engine-py (HARN-3470) ([0a7abd8](https://github.com/shadowsongs-hub/chat-engine-py/commit/0a7abd82f9f735e1a4d8b0c47a0a61a1f708ca94))
* **harnesses,runner:** add Layer 2 harness core and LocalTurnRunner (HARN-3471) ([cd091e1](https://github.com/shadowsongs-hub/chat-engine-py/commit/cd091e163b53068936ad8c25a79d4c92d58660d5))
* **harnesses,runner:** extract Layer 2 harness core and LocalTurnRunner (HARN-3471) ([7eeef0d](https://github.com/shadowsongs-hub/chat-engine-py/commit/7eeef0d6a6fc942f6485e90137dd9beddea9e9ad))
* **service,fastapi:** add the Layer 3 turn service and contract routes ([707a977](https://github.com/shadowsongs-hub/chat-engine-py/commit/707a977a84993476b98d50156c86348d403937af))
* **service,fastapi:** add the Layer 3 turn service and contract routes (HARN-3472) ([dfa9d7f](https://github.com/shadowsongs-hub/chat-engine-py/commit/dfa9d7f6d420229f91bd5d2fa01564e41083e2ef))


### Documentation

* document the Layer 3 API and the 0.1.0 install (HARN-3472) ([bdfe21d](https://github.com/shadowsongs-hub/chat-engine-py/commit/bdfe21d714703ee26994f016c341452ed59fc11d))
* **openspec:** plan extract-chat-harness-core (HARN-3471) ([736c05f](https://github.com/shadowsongs-hub/chat-engine-py/commit/736c05fd3fd2fbddc668cf9fd453a1010e30088d))
* **openspec:** plan extract-chat-turn-service (HARN-3472) ([74d732e](https://github.com/shadowsongs-hub/chat-engine-py/commit/74d732e78d297b749de22f9b21b30ee23c4d0ee6))
* **openspec:** plan extract-chat-wire-contract (HARN-3470 part 1 of 3) ([008e19b](https://github.com/shadowsongs-hub/chat-engine-py/commit/008e19ba40553457d5421c9d48f6949996068472))
