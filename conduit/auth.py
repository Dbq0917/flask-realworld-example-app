# -*- coding: utf-8 -*-
"""Request-time JWT user loading and revocation checks.

Two complementary mechanisms make already-issued tokens invalid:

* A per-user ``token_version`` is embedded in every token. Bumping it (e.g. on
  password change) invalidates *every* token ever issued to that user. The
  comparison piggybacks on the user row that ``jwt_required`` already has to
  load, so no extra database round trip is added to a request.
* Logging out a single session blacklists only that token's ``jti`` in the
  cache (handled by the blacklist callback in ``conduit.extensions``), leaving
  every other session of the same user untouched.

Tokens that carry neither signal (issued before this change) are treated as
legacy tokens and keep working until they expire, so deploying this does not
log everyone out at once.
"""
from flask_jwt_extended import get_raw_jwt
from flask_jwt_extended.exceptions import RevokedTokenError

from conduit.tokens import TOKEN_VERSION_CLAIM
from conduit.user.models import User


def load_user(identity):
    """Resolve the token subject and verify its revocation state."""
    claims = get_raw_jwt().get('user_claims', {})
    user = User.get_by_id(identity)
    if user is None:
        return None
    token_version = claims.get(TOKEN_VERSION_CLAIM)
    if token_version is not None and token_version != user.token_version:
        raise RevokedTokenError('Token has been revoked')
    return user


def identity_loader(user):
    """Serialize the token subject; only the primary key is stored."""
    return user.id
