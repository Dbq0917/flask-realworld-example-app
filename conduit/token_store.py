# -*- coding: utf-8 -*-
"""Persist revoked JWT identifiers without a database round trip."""
import time

REVOKED_TOKEN_PREFIX = 'revoked-jti:'


def _cache():
    from conduit.extensions import cache
    return cache


def token_in_blacklist(decoded_token):
    jti = decoded_token.get('jti')
    if not jti:
        return False
    return bool(_cache().get('{}{}'.format(REVOKED_TOKEN_PREFIX, jti)))


def revoke_token(decoded_token):
    jti = decoded_token.get('jti')
    if not jti:
        return False

    expires_at = decoded_token.get('exp')
    timeout = None
    if expires_at:
        timeout = max(int(float(expires_at) - time.time()), 1)

    _cache().set('{}{}'.format(REVOKED_TOKEN_PREFIX, jti), True,
                 timeout=timeout)
    return True
