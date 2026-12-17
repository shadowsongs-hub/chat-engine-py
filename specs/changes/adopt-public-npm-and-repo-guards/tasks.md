# Tasks: adopt-public-npm-and-repo-guards

<!-- opsx:tdd-header:begin -->
## Test rule for this change

A test case (TC) in this file names a behaviour that must hold. It is not a request for a new test function.

1. Before you write a test, find the tests that already drive the same code. Extend one, or add a parametrize row.
2. Write a new test function only for a behaviour that no existing test fails on.
3. See each new test fail without your change. A test that passes before the change proves nothing.
4. Cover every TC: with a new test, with an extended test, or with a note under the task, `covered by <test name>`.
5. State two numbers in the pull request: new unit test functions and added source lines. Above 5 new tests and above 1 test for each 10 added source lines, state the reason.
6. A task on a Makefile, a prompt, a document, a preset or a migration gets no unit test. Its proof is the command in its Validation line, run and quoted in the pull request.

The `testing` context has the full rules. It wins over any other test instruction in this file.
<!-- opsx:tdd-header:end -->

<!-- opsx:repos-table:begin -->
## Repositories & Branches

| Repo | Path | Branch | Role |
|------|------|--------|------|
| `chat-engine-py` | `.` | `feat/adopt-public-npm-and-repo-guards` | Code changes — conformance npm config, CI workflows, AGENTS.md, .gitignore |
| `ui` | `shadowsongs-hub/ui (read via gh api)` | `main` | Not involved — source of the repo-guards.yml pattern, read only |
| `gh-actions-commons` | `shadowsongs-hub/gh-actions-commons (read via gh api)` | `main` | Not involved — composite actions used as they are, read only |
<!-- opsx:repos-table:end -->


## 1. Public npm for conformance

<!-- opsx:phase-summary:1:begin -->
**Goal**: Install @shadowsongs-hub/chat-contract from public npm with no secret, on every PR including forks.
**Input**: origin/main with conformance/.npmrc, a GitHub Packages lock entry, and a token-gated chat-conformance job (design Context).
**Output**: No .npmrc; lockfile resolves chat-contract 0.18.0 from registry.npmjs.org; ci.yml has no NPM_TOKEN, registry-url or fork guard.
**Validation**: cd conformance && rm -rf node_modules && npm ci --ignore-scripts with no NPM_TOKEN set exits 0; uv run pytest tests/conformance -q --timeout=300 passes.
<!-- opsx:phase-summary:1:end -->


- [x] 1.1 Delete `conformance/.npmrc` and regenerate `conformance/package-lock.json` from
      public npm, with `conformance/package.json` unchanged (design D4).
<!-- opsx:tdd:1.1:begin -->
  - **Input**: rm conformance/.npmrc; cd conformance && env -u NPM_TOKEN -u NODE_AUTH_TOKEN npm install --package-lock-only --ignore-scripts --registry=https://registry.npmjs.org; then rm -rf node_modules && env -u NPM_TOKEN npm ci --ignore-scripts
  - **Expected Output**: package-lock.json chat-contract entry has resolved https://registry.npmjs.org/@shadowsongs-hub/chat-contract/-/chat-contract-0.18.0.tgz and integrity sha512-v3icJB3k...ni+cQ==; npm ci exits 0; git grep npm.pkg.github.com -- conformance prints nothing
  - **Validation**: npm ci exit 0 without a token; git diff shows package.json unchanged
<!-- opsx:tdd:1.1:end -->
- [x] 1.2 Edit the `chat-conformance` job in `.github/workflows/ci.yml`: remove the fork-PR
      `if:` and its comment, the `registry-url`/`scope` inputs and their comment, and the
      `NPM_TOKEN`/`NODE_AUTH_TOKEN` env block and its comment (design D5).
<!-- opsx:tdd:1.2:begin -->
  - **Input**: git grep -nE 'NPM_TOKEN|NODE_AUTH_TOKEN|npm.pkg.github.com|head.repo.full_name' -- .github/workflows/ci.yml; python3 -c "import yaml;yaml.safe_load(open('.github/workflows/ci.yml'))"
  - **Expected Output**: grep prints nothing; YAML parses
  - **Validation**: Both commands as stated; chat-conformance passes in the PR's CI (task 3.2)
<!-- opsx:tdd:1.2:end -->

## 2. Repo guards

<!-- opsx:phase-summary:2:begin -->
**Goal**: Fail CI on private-detail leaks and release-please drift, and remove the existing leaks.
**Input**: Phase 1 done; ui repo-guards.yml content (design D3); dry-run finding list (design Context).
**Output**: repo-guards.yml with two jobs; AGENTS.md and .gitignore free of findings.
**Validation**: hygiene.py with the workflow's ignore-paths and extra-patterns reports 0 findings; lint.py passes.
<!-- opsx:phase-summary:2:end -->


- [ ] 2.1 Add `.github/workflows/repo-guards.yml` copied from `shadowsongs-hub/ui`, with
      `specs/` and `CHANGELOG.md` added to `ignore-paths` and one header line saying why
      (design D1, D2, D3).
<!-- opsx:tdd:2.1:begin -->
  - **Input**: diff <(gh api repos/shadowsongs-hub/ui/contents/.github/workflows/repo-guards.yml --jq .content | base64 -d) .github/workflows/repo-guards.yml
  - **Expected Output**: Only differences: the added header line and the two added ignore-paths lines (specs/, CHANGELOG.md)
  - **Validation**: diff shows exactly those additions; YAML parses
<!-- opsx:tdd:2.1:end -->
- [ ] 2.2 Scrub `AGENTS.md` lines 18 and 21 and add the guard bullet under *Code & Testing
      Conventions* (design D6).
- [ ] 2.3 Remove the `.agentic-beacon` lines and the tool-named block markers from
      `.gitignore`; keep the `.claude/` and `.opencode/` lines under a neutral comment
      (design D6).

## 3. Verify

<!-- opsx:phase-summary:3:begin -->
**Goal**: Prove both guards and conformance pass locally and in the PR's CI.
**Input**: Phases 1 and 2 committed on the feature branch.
**Output**: PR body quotes local guard output; all four CI jobs green.
**Validation**: gh pr checks shows check, chat-conformance, release-please-lint and public-repo-hygiene passing.
<!-- opsx:phase-summary:3:end -->


- [ ] 3.1 Run `public-repo-hygiene` `hygiene.py` from `gh-actions-commons` locally with the
      exact `ignore-paths` and `extra-patterns` of `repo-guards.yml`; it reports 0 findings.
      Run `release-please-lint` `lint.py`; it passes. Quote both outputs in the PR body.
<!-- opsx:tdd:3.1:begin -->
  - **Input**: Fetch public-repo-hygiene/hygiene.py and release-please-lint/lint.py from gh-actions-commons main; python3 -I hygiene.py --root . --ignore-path .github/workflows/repo-guards.yml --ignore-path specs/ --ignore-path CHANGELOG.md --extra-pattern <each of the 4 patterns>; python3 -I lint.py --root . --config release-please-config.json --manifest .release-please-manifest.json --workflows-dir .github/workflows
  - **Expected Output**: hygiene.py prints 'public-repo-hygiene: 0 findings' (or no findings) and exits 0; lint.py prints 'release-please-lint: passed' and exits 0
  - **Validation**: Both exit 0; outputs quoted in PR body
<!-- opsx:tdd:3.1:end -->
- [ ] 3.2 Confirm the PR's CI runs `check`, `chat-conformance`, `release-please-lint` and
      `public-repo-hygiene`, and all pass.
<!-- opsx:tdd:3.2:begin -->
  - **Input**: gh pr checks <pr>
  - **Expected Output**: check, chat-conformance, release-please-lint, public-repo-hygiene all pass; chat-conformance is not skipped
  - **Validation**: All four listed and green
<!-- opsx:tdd:3.2:end -->

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-17
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 5 task(s)
- 0 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
