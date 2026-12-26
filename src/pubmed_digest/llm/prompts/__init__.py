"""Versioned prompt templates (ADR-0002 grounding rules, ADR-0004 version hashes)."""

from .synthesis import format_paper, synthesis_prompt
from .template import PromptTemplate, RenderedPrompt, load_template

__all__ = [
    "PromptTemplate",
    "RenderedPrompt",
    "format_paper",
    "load_template",
    "synthesis_prompt",
]
