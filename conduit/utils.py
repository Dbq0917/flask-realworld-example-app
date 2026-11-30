# -*- coding: utf-8 -*-
"""Helper utilities and decorators."""
from flask_jwt_extended import get_jwt_claims

from conduit.user.models import User  # noqa


def jwt_identity(user_id):
    user = User.get_by_id(user_id)
    if user is None:
        return None
    if get_jwt_claims().get('token_version', 0) != (user.token_version or 0):
        return None
    return user


def identity_loader(user):
    return user.id


def user_claims_loader(user):
    return {'token_version': user.token_version or 0}
