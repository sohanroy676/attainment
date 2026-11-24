"""GitHub Codespaces: dev settings plus the forwarded-port host name (https at the edge)."""

import os

from .dev import *  # noqa: F403
from .dev import ALLOWED_HOSTS as _DEV_HOSTS

_DOMAIN = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
ALLOWED_HOSTS = [*_DEV_HOSTS, f".{_DOMAIN}"]
CSRF_TRUSTED_ORIGINS = [f"https://*.{_DOMAIN}"]
# The forwarding proxy terminates TLS and tells Django the original scheme.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
