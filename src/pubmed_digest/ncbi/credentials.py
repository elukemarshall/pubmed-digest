"""Read the NCBI key from the environment and build a client with it (SPEC §8).

NCBI allows 3 requests per second without an API key and 10 with one. The key
is a secret, so it comes from an environment variable, never from
``models.toml`` or the command line, and nothing here ever prints it.

Two rules:

- **Hidden by default.** The key is held as a ``SecretStr``, which prints as
  stars. Reading the real value takes an explicit ``reveal_api_key()`` call,
  so every place that touches it is easy to find. Error messages name the
  variable, never its value.
- **One key, both users.** The limiter needs to know whether there is a key
  and the client needs to send it. If they disagree, we call NCBI at 10
  requests per second without a key and get errors back. ``build_client`` is
  the one place that hands the same key to both.
"""

from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .cache import ResponseCache
from .client import NCBIClient
from .http import UrllibTransport
from .rate_limit import RateLimiter
from .retry import RetryPolicy

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from pubmed_digest.config import NCBIConfig

    from .client import Transport
    from .rate_limit import MonotonicClock, Sleeper

API_KEY_VAR = "NCBI_API_KEY"
EMAIL_VAR = "NCBI_EMAIL"


class NCBICredentials(BaseModel):
    """Who we are to NCBI. Both fields are optional.

    ``email`` is personal rather than secret, so it is only left out of the
    repr. ``hide_input_in_errors`` matters for the key: without it, a Pydantic
    error message quotes the value it rejected.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    api_key: SecretStr | None = None
    email: str | None = Field(default=None, repr=False)

    def reveal_api_key(self) -> str | None:
        """Return the real key, or None. The only way to read it in plain text."""
        return None if self.api_key is None else self.api_key.get_secret_value()


def read_setting(name: str, environ: Mapping[str, str]) -> str | None:
    """Return ``environ[name]`` without surrounding whitespace, or None if unset.

    A blank value counts as unset, because that is what a copied
    ``.env.example`` contains.

    Raises:
        ValueError: if whitespace is left inside the value, which means a bad
            paste. The message names the variable and never quotes the value.
    """
    value = environ.get(name, "").strip()
    if not value:
        return None
    if len(value.split()) > 1:
        msg = f"{name} has whitespace inside it; check for a bad paste"
        raise ValueError(msg)
    return value


def load_credentials(environ: Mapping[str, str] | None = None) -> NCBICredentials:
    """Read NCBI credentials from ``environ`` (the real environment by default).

    Raises:
        ValueError: if either variable has whitespace inside it.
    """
    source = os.environ if environ is None else environ
    api_key = read_setting(API_KEY_VAR, source)
    return NCBICredentials(
        api_key=None if api_key is None else SecretStr(api_key),
        email=read_setting(EMAIL_VAR, source),
    )


def build_client(
    ncbi: NCBIConfig,
    credentials: NCBICredentials,
    *,
    cache_dir: Path | None = None,
    transport: Transport | None = None,
    clock: MonotonicClock = time.monotonic,
    sleep: Sleeper = time.sleep,
) -> NCBIClient:
    """Build the client a real run uses from ``[ncbi]`` config and credentials.

    The limiter runs at the keyed rate only when the client also sends the key.
    ``cache_dir=None`` means no cache. ``transport=None`` means real HTTPS.
    Building a client makes no request.
    """
    api_key = credentials.reveal_api_key()
    cache = None if cache_dir is None else ResponseCache(cache_dir, ncbi.cache_ttl_hours)
    return NCBIClient(
        UrllibTransport() if transport is None else transport,
        RateLimiter.from_config(ncbi, api_key=api_key, clock=clock, sleep=sleep),
        RetryPolicy(),
        cache,
        api_key=api_key,
        email=credentials.email,
        sleep=sleep,
    )
