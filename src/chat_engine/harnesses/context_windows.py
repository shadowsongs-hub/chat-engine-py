"""The documented context window of a chat model, per harness (design D1-D6).

None of the agy, opencode and codex CLIs reports a window in its stream, so the window comes from
the windows the vendors publish. Each harness has its own catalog, because one model id can have
a different window under each harness (design D2). A model or harness not in a catalog gives None:
a missing meter is better than a wrong one.
"""

from chat_engine.harnesses.agy_usage import split_agy_effort
from chat_engine.harnesses.pricing import _DATE_SUFFIX
from chat_engine.harnesses.registry import AGY_HARNESS, CODEX_HARNESS, OPENCODE_HARNESS

# Antigravity models, read from https://antigravity.google/docs/models on 2027-01-01. The page
# documents a window only for Gemini Neon and Gemini Helium ("Up to 512K tokens"). Carbon,
# Hydrogen, the Orchestrator ids and the Claude models under agy have no documented window.
AGY_CONTEXT_WINDOWS: dict[str, int] = {
    "gemini-4-neon": 512_000,
    "gemini-helium": 512_000,
}

# Codex "Default context in Codex", read from https://learn.chatgpt.com/docs/models on
# 2027-01-01. Terra and Luna have no Codex default on that page, so they are left out.
CODEX_CONTEXT_WINDOWS: dict[str, int] = {
    "gpt-6.3-astra": 272_000,
    "gpt-6.2-sol": 500_000,
}

# Vendor API windows read on 2027-01-01. Claude: https://platform.claude.com/docs/en/about-claude/models/overview
# (1M tokens). GPT: https://developers.openai.com/api/docs/models (context window 1,050,000).
# opencode calls the vendor API through its provider, so it reports these values.
OPENCODE_CONTEXT_WINDOWS: dict[str, int] = {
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

_CATALOGS: dict[str, dict[str, int]] = {
    AGY_HARNESS: AGY_CONTEXT_WINDOWS,
    CODEX_HARNESS: CODEX_CONTEXT_WINDOWS,
    OPENCODE_HARNESS: OPENCODE_CONTEXT_WINDOWS,
}


def _base_model_id(model: str) -> str:
    """The catalog key of a model id as a harness reports it (design D6)."""
    without_variant = model.partition("#")[0]  # opencode `#<variant>`
    without_provider = without_variant.rpartition("/")[2]  # opencode `<providerID>/`
    without_effort = split_agy_effort(without_provider)[0]  # agy `-<effort>`
    return _DATE_SUFFIX.sub("", without_effort)  # `-YYYYMMDD`


def context_window_for_model(model: str | None, *, harness: str) -> int | None:
    """The documented context window of *model* under *harness*, or None."""
    if not model:
        return None
    catalog = _CATALOGS.get(harness)
    if catalog is None:
        return None
    return catalog.get(_base_model_id(model))
