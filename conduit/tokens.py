# -*- coding: utf-8 -*-
"""Stateless token revocation primitives.

This module deliberately does not import any application model so it can be
imported from the extension bootstrap without creating import cycles. The
request-time user/version checks live in ``conduit.auth``.
"""
from datetime import datetime

from conduit.extensions import cache

TOKEN_VERSION_CLAIM = 'token_version'
BLACKLIST_KEY_PREFIX = 'revoked-jti:'
# Safety net for environments where the token lifetime is not configured.
DEFAULT_TOKEN_TTL = 30 * 24 * 60 * 60


def add_identity_claims(identity):
    """Custom claims baked into every freshly minted access token."""
    if hasattr(identity, TOKEN_VERSION_CLAIM):
        return {TOKEN_VERSION_CLAIM: identity.token_version}
    return {}


def blacklist_key(jti):
    return BLACKLIST_KEY_PREFIX + jti


def is_blacklisted(jti):
    if not jti:
        return False
    return bool(cache.get(blacklist_key(jti)))


def revoke_token(decoded_token):
    """Blacklist a single token until it would have expired anyway."""
    jti = decoded_token.get('jti')
    if not jti:
        return
    exp = decoded_token.get('exp')
    if exp is not None:
        ttl = int(exp - datetime.utcnow().timestamp())
        ttl = max(1, min(ttl, DEFAULT_TOKEN_TTL))
    else:
        ttl = DEFAULT_TOKEN_TTL
    cache.set(blacklist_key(jti), True, timeout=ttl)
