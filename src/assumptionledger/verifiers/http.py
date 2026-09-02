"""The ``http_status`` verifier.

The important case here is the network being down. "I could not reach the endpoint" is
never evidence that the endpoint is healthy, and it is never evidence that it is broken
either - it is ``unverifiable``. A response that arrives with the wrong status code *is*
an answer, so that is ``contradicted``.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

from .base import (
    VerifierConfigError,
    VerifierContext,
    VerifierResult,
    VerifierUnavailable,
    register,
)

_ALLOWED_SCHEMES = ("http", "https")


@register(
    "http_status",
    description=(
        "Check that a URL responds with an expected HTTP status code. Makes an outbound "
        "request, so it is refused unless --allow-network is passed."
    ),
    performs_network=True,
    config_keys=("url", "expect", "method", "timeout"),
)
def http_status(config: Mapping[str, Any], ctx: VerifierContext) -> VerifierResult:
    if not ctx.allow_network:
        # Belt and braces, as with command verifiers: the engine refuses first, and if
        # that is ever bypassed we still refuse into UNVERIFIABLE rather than a pass.
        raise VerifierUnavailable(
            "network verifiers are disabled; re-run with --allow-network if you want this "
            "machine to call the URLs in this ledger"
        )
    url = config.get("url")
    if not url:
        raise VerifierConfigError("missing required config key 'url'")
    url = str(url)
    if not url.lower().startswith(_ALLOWED_SCHEMES):
        # file:// would turn a URL check into a local file read; refuse rather than guess.
        raise VerifierConfigError(f"url must be http or https, got {url!r}")

    expected = int(config.get("expect", 200))
    method = str(config.get("method", "GET")).upper()
    timeout = float(config.get("timeout", ctx.timeout))

    request = urllib.request.Request(url, method=method)
    status: int
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(response.status)
    except urllib.error.HTTPError as exc:
        # A 4xx/5xx is a real answer from a real server.
        status = int(exc.code)
    except urllib.error.URLError as exc:
        raise VerifierUnavailable(f"could not reach {url}: {exc.reason}") from exc
    except (TimeoutError, OSError) as exc:
        raise VerifierUnavailable(f"could not reach {url}: {exc}") from exc

    detail = {"url": url, "method": method, "expected": expected, "status": status}
    if status == expected:
        return VerifierResult.verified(f"{method} {url} -> {status}", **detail)
    return VerifierResult.contradicted(f"{method} {url} -> {status}, expected {expected}", **detail)
