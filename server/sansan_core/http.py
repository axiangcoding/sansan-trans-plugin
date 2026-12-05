"""HTTP helpers for the OpenAI-compatible providers."""

from __future__ import annotations

import urllib.parse
import urllib.request

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def opener_for(url: str) -> urllib.request.OpenerDirector:
    """Opener that reaches a local service directly and a remote one via the system proxy.

    ``urllib`` sends ``http://127.0.0.1`` requests to the system proxy when the
    proxy settings do not exclude loopback, which breaks local model servers
    such as Ollama. Remote endpoints keep using the proxy, which is what
    cloud APIs need behind a firewall.
    """
    host = urllib.parse.urlsplit(url).hostname or ""
    if host in _LOOPBACK_HOSTS:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()
