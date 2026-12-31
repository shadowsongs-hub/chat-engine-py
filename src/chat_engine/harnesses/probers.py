"""The host-side login and model probes (design D12).

A probe runs local commands only: no model is called, and no command output is kept except the
login flag and the model list.
"""

import json
import subprocess
from datetime import UTC, datetime

from chat_engine.harnesses.agy_usage import (
    AgyUsageBucket,
    AgyUsageGroup,
    UsageRunner,
    agy_quota_state,
    read_agy_usage,
    split_agy_effort,
)
from chat_engine.harnesses.base import (
    EFFORT_LEVELS,
    HarnessModel,
    ProbeOutcome,
    ProbeRunner,
    QuotaGroupSnapshot,
    QuotaSnapshot,
    QuotaUsage,
    QuotaWindowSnapshot,
    hash_account_id,
    quota_fraction,
    quota_status,
)
from chat_engine.harnesses.codex_usage import read_codex_quota

#: The claude-code models the console offers: the aliases and the versioned IDs, as the fallback
#: when a probe has no models.
CLAUDE_MODELS: tuple[str, ...] = (
    "opus",
    "sonnet",
    "haiku",
    "claude-opus-5-6",
    "claude-sonnet-5-6",
)

#: The OpenCode Go provider id. This module no longer filters on it.
GO_PROVIDER = "opencode-go"

#: The text agy prints when no account is signed in, lower-cased for the match.
_AGY_SIGN_IN = "sign in"


class ClaudeProber:
    """``claude auth status --json``. Reads ``loggedIn`` and, when logged in, ``orgId``.

    ``orgId`` is reported only as ``hash_account_id(orgId)``; ``email`` is never read.
    """

    def login(self, binary: str, run: ProbeRunner) -> ProbeOutcome:
        completed = run([binary, "auth", "status", "--json"])
        if completed is None:
            return ProbeOutcome("unknown", "probe_failed", "login check did not finish")
        # The CLI can exit 1 while printing {"loggedIn": false}, so read the JSON first.
        try:
            payload = json.loads(completed.stdout)
        except ValueError:
            payload = None
            is_json = False
        else:
            is_json = True
        logged_in = payload.get("loggedIn") if isinstance(payload, dict) else None
        if logged_in is False:
            return ProbeOutcome("logged_out", "not_logged_in", "not logged in")
        if completed.returncode != 0:
            return ProbeOutcome(
                "unknown", "probe_failed", f"exit status {completed.returncode}"
            )
        if not is_json:
            return ProbeOutcome("unknown", "probe_failed", "login output is not JSON")
        if logged_in is True:
            org_id = payload.get("orgId")
            account_key = (
                hash_account_id(org_id) if isinstance(org_id, str) and org_id else None
            )
            return ProbeOutcome("logged_in", "pass", account_key=account_key)
        return ProbeOutcome("unknown", "probe_failed", "login output has no loggedIn")

    def models(self, binary: str, run: ProbeRunner) -> tuple[HarnessModel, ...]:
        """The fixed table of aliases and versioned IDs: no CLI call."""
        return tuple(
            HarnessModel(id=model, efforts=tuple(EFFORT_LEVELS))
            for model in CLAUDE_MODELS
        )

    def quota(self, binary: str, run: ProbeRunner) -> QuotaSnapshot | None:
        """None. claude's quota is observed from its own stream, so no command runs here."""
        return None


class OpencodeProber:
    """opencode 2 across all connected providers. Lists models locally, no model call.

    The login check uses ``opencode auth list --standalone --format json``; any integration
    with at least one connection means a provider is connected. A provider set by an
    environment variable or ``opencode.json`` has no stored connection, so when ``auth list``
    shows none (or fails) the login check falls back to ``opencode api GET /api/model``: at
    least one paid model listed there also means logged in. The model read uses
    ``opencode api GET /api/model``.

    On the ``auth list`` path, a provider whose connection ``label`` names an account
    (differs from the entry ``name`` and ``id``) reports ``hash_account_id(label)``
    keyed by provider id in ``provider_account_keys``. API-key and env connections
    name no account, so they report no key. The ``/api/model`` fallback reports no keys.
    """

    def login(self, binary: str, run: ProbeRunner) -> ProbeOutcome:
        outcome = self._login_from_auth_list(binary, run)
        if outcome.login == "logged_in":
            return outcome
        if self.models(binary, run) is not None:
            return ProbeOutcome("logged_in", "pass")
        return outcome

    def _login_from_auth_list(self, binary: str, run: ProbeRunner) -> ProbeOutcome:
        completed = run([binary, "auth", "list", "--standalone", "--format", "json"])
        if completed is None:
            return ProbeOutcome("unknown", "probe_failed", "login check did not finish")
        if completed.returncode != 0:
            return ProbeOutcome(
                "unknown", "probe_failed", f"exit status {completed.returncode}"
            )
        try:
            payload = json.loads(completed.stdout)
        except ValueError:
            return ProbeOutcome("unknown", "probe_failed", "login output is not JSON")
        if not isinstance(payload, list):
            return ProbeOutcome(
                "unknown", "probe_failed", "login output is not a JSON list"
            )
        if any(
            isinstance(entry, dict)
            and isinstance(entry.get("connections"), list)
            and bool(entry["connections"])
            for entry in payload
        ):
            return ProbeOutcome(
                "logged_in",
                "pass",
                provider_account_keys=_provider_account_keys(payload),
            )
        return ProbeOutcome(
            "logged_out", "not_logged_in", "no OpenCode provider is connected"
        )

    def models(self, binary: str, run: ProbeRunner) -> tuple[HarnessModel, ...] | None:
        completed = run([binary, "api", "GET", "/api/model"])
        if completed is None or completed.returncode != 0:
            return None
        return parse_api_models(completed.stdout) or None

    def quota(self, binary: str, run: ProbeRunner) -> QuotaSnapshot | None:
        """None. opencode's quota is not probed, so no command runs here."""
        return None


class AgyProber:
    """``agy models``: the model list, which needs a sign-in and no model call.

    agy exposes no account scope, so no account key is reported.
    """

    def login(self, binary: str, run: ProbeRunner) -> ProbeOutcome:
        completed = run([binary, "models"])
        if completed is None:
            return ProbeOutcome("unknown", "probe_failed", "login check did not finish")
        if completed.returncode == 0:
            if agy_model_ids(completed.stdout):
                return ProbeOutcome("logged_in", "pass")
            return ProbeOutcome("unknown", "probe_failed", "no models listed")
        if _AGY_SIGN_IN in (completed.stdout + completed.stderr).lower():
            return ProbeOutcome("logged_out", "not_logged_in", "not signed in to agy")
        return ProbeOutcome(
            "unknown", "probe_failed", f"exit status {completed.returncode}"
        )

    def models(self, binary: str, run: ProbeRunner) -> tuple[HarnessModel, ...] | None:
        completed = run([binary, "models"])
        if completed is None or completed.returncode != 0:
            return None
        return _agy_models(completed.stdout) or None

    def quota(self, binary: str, run: ProbeRunner) -> QuotaSnapshot | None:
        """The agy quota groups from ``agy usage --json``: no model call.

        ``run`` is the probe's command runner, and it is the only process this makes. The supplied
        ProbeRunner controls the timeout: the adapter discards the usage reader's timeout kwarg.
        Returns None when the usage is unreadable or has no group with a window. A window whose
        reset time cannot be converted to UTC keeps its other fields with ``resets_at`` None.
        Never raises.
        """
        try:
            groups = read_agy_usage(binary, _usage_runner(run))
        except (ValueError, OverflowError, RecursionError):
            return None
        if groups is None:
            return None
        snapshots = tuple(
            snapshot
            for snapshot in map(_agy_group_snapshot, groups)
            if snapshot is not None
        )
        return QuotaSnapshot(groups=snapshots) if snapshots else None


class CodexProber:
    """``codex login status`` and ``codex debug models``. Local commands only, no model call (D13).

    The login check accepts any sign-in (ChatGPT, API key or token). The model list keeps the
    ``visibility == "list"`` models, with the efforts that are in ``EFFORT_LEVELS``.
    """

    def login(self, binary: str, run: ProbeRunner) -> ProbeOutcome:
        completed = run([binary, "login", "status"])
        if completed is None:
            return ProbeOutcome("unknown", "probe_failed", "login check did not finish")
        if completed.returncode == 0:
            return ProbeOutcome("logged_in", "pass")
        if "not logged in" in (completed.stdout + completed.stderr).lower():
            return ProbeOutcome("logged_out", "not_logged_in", "not logged in")
        return ProbeOutcome(
            "unknown", "probe_failed", f"exit status {completed.returncode}"
        )

    def models(self, binary: str, run: ProbeRunner) -> tuple[HarnessModel, ...] | None:
        completed = run([binary, "debug", "models"])
        if completed is None or completed.returncode != 0:
            return None
        return _codex_models(completed.stdout) or None

    def quota(self, binary: str, run: ProbeRunner) -> QuotaSnapshot | None:
        """The codex rate limits from a short-lived ``codex app-server``: no model call.

        ``run`` is not used. The exchange holds the child's stdin open until the answer arrives,
        which ``ProbeRunner`` cannot do, so the child is started here and always ended before this
        returns (design D6). A consumer that swaps in a fake ``run`` still starts a real child. It
        may block for up to about 17 seconds, so call it off the event loop.
        """
        return read_codex_quota(binary)


def _usage_runner(run: ProbeRunner) -> UsageRunner:
    """Adapt a ``ProbeRunner`` to the ``subprocess.run`` shape the agy usage reader calls.

    The keyword arguments are ignored: the probe runner has its own timeout. A probe that did not
    finish raises ``SubprocessError``, which the reader turns into None.
    """

    def usage(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        completed = run(argv)
        if completed is None:
            raise subprocess.SubprocessError("agy usage did not finish")
        return completed

    return usage


def _agy_group_snapshot(group: AgyUsageGroup) -> QuotaGroupSnapshot | None:
    """One agy group as a snapshot, or None when it has no bucket."""
    if not group.buckets:
        return None
    return QuotaGroupSnapshot(
        name=group.name,
        windows=tuple(_agy_window_snapshot(bucket) for bucket in group.buckets),
    )


def _agy_window_snapshot(bucket: AgyUsageBucket) -> QuotaWindowSnapshot:
    """One agy bucket. A disabled window reports no fraction, not the CLI's 1."""
    fraction = (
        None
        if bucket.disabled or bucket.remaining_fraction is None
        else quota_fraction(bucket.remaining_fraction)
    )
    return QuotaWindowSnapshot(
        window=bucket.window or bucket.id,
        remaining_fraction=fraction,
        resets_at=_agy_reset(bucket.reset_time),
        disabled=bucket.disabled,
        status=None if bucket.disabled else quota_status(fraction),
    )


def _agy_reset(reset_time: datetime | None) -> datetime | None:
    """The reset as UTC, or None when it is absent or cannot be converted (e.g. year 0001)."""
    if reset_time is None:
        return None
    try:
        return reset_time.astimezone(UTC)
    except (OverflowError, ValueError):
        return None


def _codex_models(text: str) -> tuple[HarnessModel, ...]:
    """The listed models of ``codex debug models``, in catalog order, with their known efforts."""
    try:
        payload = json.loads(text)
    except ValueError:
        return ()
    rows = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return ()
    models: list[HarnessModel] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("visibility") != "list":
            continue
        slug = row.get("slug")
        if not isinstance(slug, str) or not slug:
            continue
        levels = row.get("supported_reasoning_levels")
        offered = {
            level.get("effort")
            for level in (levels if isinstance(levels, list) else [])
            if isinstance(level, dict)
        }
        efforts = tuple(effort for effort in EFFORT_LEVELS if effort in offered)
        models.append(HarnessModel(id=slug, efforts=efforts))
    return tuple(models)


def agy_quota_usage(model: str) -> QuotaUsage | None:
    """The usage of a model's agy quota family, or None when ``agy usage`` gives no answer."""
    state = agy_quota_state(model)
    if state is None:
        return None
    window = state.window or state.bucket or "quota"
    return QuotaUsage(
        exhausted=state.exhausted,
        resets_at=state.resets_at,
        detail=f"{state.group} {window} 0% left",
    )


def agy_model_ids(text: str) -> tuple[str, ...]:
    """The ids of the ``<id>\\t<label>`` lines of ``agy models``, in order.

    The "Fetching…" line has no tab and is skipped.
    """
    ids: list[str] = []
    for line in text.splitlines():
        if "\t" not in line:
            continue
        model_id = line.split("\t", 1)[0].strip()
        if model_id:
            ids.append(model_id)
    return tuple(ids)


def _agy_models(text: str) -> tuple[HarnessModel, ...]:
    """The models of ``agy models``, one per base model, in the order agy lists them.

    The ``<base>-<effort>`` ids of one base become that base with those efforts, in the order of
    ``EFFORT_LEVELS``. An id with no effort suffix, such as an Orchestrator model, takes no effort.
    """
    bases: dict[str, list[str]] = {}
    for model_id in agy_model_ids(text):
        base, effort = split_agy_effort(model_id)
        efforts = bases.setdefault(base, [])
        if effort is not None and effort not in efforts:
            efforts.append(effort)
    return tuple(
        HarnessModel(id=base, efforts=tuple(sorted(efforts, key=EFFORT_LEVELS.index)))
        for base, efforts in bases.items()
    )


def _provider_account_keys(payload: list[object]) -> tuple[tuple[str, str], ...]:
    """One hashed key per provider whose connections name exactly one account.

    A connection names an account when its ``label`` is a non-empty string that differs
    from the entry's ``name`` and ``id``. Malformed shapes are skipped, never raised.
    """
    pairs: list[tuple[str, str]] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        provider_id = entry.get("id")
        connections = entry.get("connections")
        if not isinstance(provider_id, str) or not provider_id:
            continue
        if not isinstance(connections, list) or not connections:
            continue
        name = entry.get("name")
        labels: set[str] = set()
        for connection in connections:
            if not isinstance(connection, dict):
                continue
            label = connection.get("label")
            if not isinstance(label, str) or not label:
                continue
            if label == name or label == provider_id:
                continue
            labels.add(label)
        if len(labels) == 1:
            pairs.append((provider_id, hash_account_id(next(iter(labels)))))
    pairs.sort(key=lambda pair: pair[0])
    return tuple(pairs)


def parse_api_models(text: str) -> tuple[HarnessModel, ...]:
    """The connected-provider models in ``opencode api GET /api/model``, with variants as efforts.

    Each id is ``<providerID>/<modelID>``, the form ``opencode run -m`` takes. Free built-in
    models (``settings.apiKey == "public"``) are skipped. A server that has not loaded its
    catalog yet answers an empty list, which reads as no models.
    """
    try:
        payload = json.loads(text)
    except ValueError:
        return ()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return ()
    models: list[HarnessModel] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        settings = row.get("settings")
        if isinstance(settings, dict) and settings.get("apiKey") == "public":
            continue
        provider_id = row.get("providerID")
        model_id = row.get("modelID")
        if (
            not isinstance(provider_id, str)
            or not provider_id
            or not isinstance(model_id, str)
            or not model_id
        ):
            continue
        variants = row.get("variants")
        efforts = tuple(
            v["id"]
            for v in (variants if isinstance(variants, list) else [])
            if isinstance(v, dict) and isinstance(v.get("id"), str)
        )
        models.append(HarnessModel(id=f"{provider_id}/{model_id}", efforts=efforts))
    return tuple(models)
