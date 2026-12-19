"""When to retry a failed web request. No Picard imports.

Picard's web service retries 429 and 503 replies itself, with backoff, but
hands every other failure straight to the plugin, including a request that
timed out (Picard's network transfer timeout, 30 seconds by default) or lost
its connection. Those usually pass, so the plugin retries them a few times.
"""

from __future__ import annotations

NETWORK_RETRIES = 2
NETWORK_RETRY_WAIT_S = 3  # times the attempt number: 3 s, then 6 s


def is_transient(status: int) -> bool:
    """A failure worth retrying: no HTTP reply at all (timeout, dropped connection,
    name lookup) or a passing server error. 429 and 503 have already been retried by Picard."""
    return status == 0 or status in (500, 502, 504)


def retry_wait_s(attempt: int) -> int:
    return NETWORK_RETRY_WAIT_S * attempt
