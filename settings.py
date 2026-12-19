"""Plugin settings: names, defaults, and the API key lookup."""

from __future__ import annotations

import os

API_KEY_ENV = "ANTHROPIC_API_KEY"

ANTHROPIC_API_KEY = "anthropic_api_key"
CLAUDE_MODEL = "claude_model"
AUTO_ANALYZE = "auto_analyze"
TITLE_INSTRUMENTAL = "title_instrumental"
WIKIPEDIA_LOOKUP = "wikipedia_lookup"

# Claude Haiku 5.5: Anthropic's model for high-volume classification.
DEFAULT_CLAUDE_MODEL = "claude-haiku-5-5"

DEFAULTS = {
    ANTHROPIC_API_KEY: "",
    CLAUDE_MODEL: DEFAULT_CLAUDE_MODEL,
    AUTO_ANALYZE: True,
    TITLE_INSTRUMENTAL: True,
    WIKIPEDIA_LOOKUP: True,
}


def register(api) -> None:
    for name, default in DEFAULTS.items():
        api.plugin_config.register_option(name, default)


def env_api_key() -> str:
    return os.environ.get(API_KEY_ENV, "").strip()


def api_key(api) -> str:
    """The Anthropic API key: the environment variable first, then the options page. Empty if none."""
    return env_api_key() or str(api.plugin_config[ANTHROPIC_API_KEY] or "").strip()


def claude_model(api) -> str:
    """The Claude model ID from the options page, or the default when it is blank."""
    return str(api.plugin_config[CLAUDE_MODEL] or "").strip() or DEFAULT_CLAUDE_MODEL
