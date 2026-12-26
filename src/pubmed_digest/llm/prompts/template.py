"""Prompt templates as versioned data files (ADR-0003 caching, ADR-0004 reports).

A prompt is part of the program: change a word and the output changes. So the
text lives in files that show up in a diff, and each template has a ``version``
computed from its own content. Nobody has to remember to bump a number.

Each prompt is a directory under ``templates/`` with two files. ``system.txt`` has the rules and
never changes between runs. ``user.txt`` has ``$name`` placeholders for the data.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from importlib import resources
from string import Template
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

TEMPLATE_NAMES: frozenset[str] = frozenset({"synthesis"})
VERSION_LENGTH = 12


@dataclass(frozen=True, slots=True)
class RenderedPrompt:
    """The two messages for one LLM call, plus which template produced them."""

    name: str
    version: str
    system: str
    user: str


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    """A named pair of system rules and a user message with ``$name`` placeholders."""

    name: str
    system: str
    user: str

    @property
    def version(self) -> str:
        """Return a short SHA-256 digest of the template text.

        The two parts are hashed as a JSON list, so moving text from one part to
        the other changes the version. The name is left out: renaming a prompt
        does not change what the model reads.
        """
        material = json.dumps([self.system, self.user])
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:VERSION_LENGTH]

    def render(self, values: Mapping[str, str]) -> RenderedPrompt:
        """Fill the user message's placeholders with ``values``.

        Values are inserted once and never re-scanned, so a ``$name`` inside a
        paper's title stays as text. ``system`` is used exactly as written.

        Raises:
            ValueError: if ``values`` is missing a placeholder or has an extra one.
        """
        template = Template(self.user)
        expected, supplied = set(template.get_identifiers()), set(values)
        if expected != supplied:
            missing = sorted(expected - supplied)
            extra = sorted(supplied - expected)
            msg = f"prompt {self.name!r}: missing values {missing}, unexpected values {extra}"
            raise ValueError(msg)
        return RenderedPrompt(
            name=self.name,
            version=self.version,
            system=self.system,
            user=template.substitute(values),
        )


def load_template(name: str) -> PromptTemplate:
    """Load a template that ships with the package.

    Raises:
        ValueError: if ``name`` is not a known template.
    """
    if name not in TEMPLATE_NAMES:
        msg = f"unknown prompt template: {name!r}"
        raise ValueError(msg)
    folder = resources.files(__name__.rpartition(".")[0]) / "templates" / name
    return PromptTemplate(
        name=name,
        system=(folder / "system.txt").read_text(encoding="utf-8"),
        user=(folder / "user.txt").read_text(encoding="utf-8"),
    )
