# -*- coding: utf-8 -*-
"""User views."""
from flask import Blueprint, request
from flask_apispec import use_kwargs, marshal_with
from flask_jwt_extended import jwt_required, jwt_optional, create_access_token, current_user
from sqlalchemy.exc import IntegrityError

from conduit.database import db
from conduit.exceptions import InvalidUsage
from conduit.articles.models import (Article, Comment, delete_articles_cascade,
                                     favoriter_assoc)
from conduit.profile.models import UserProfile, followers_assoc
from .models import User
from .serializers import user_schema

blueprint = Blueprint('user', __name__)


@blueprint.route('/api/users', methods=('POST',))
@use_kwargs(user_schema)
@marshal_with(user_schema)
def register_user(username, password, email, **kwargs):
    try:
        userprofile = UserProfile(User(username, email, password=password, **kwargs).save()).save()
        userprofile.user.token = create_access_token(identity=userprofile.user)
    except IntegrityError:
        db.session.rollback()
        raise InvalidUsage.user_already_registered()
    return userprofile.user


@blueprint.route('/api/users/login', methods=('POST',))
@jwt_optional
@use_kwargs(user_schema)
@marshal_with(user_schema)
def login_user(email, password, **kwargs):
    user = User.query.filter_by(email=email).first()
    if user is not None and user.check_password(password):
        user.token = create_access_token(identity=user, fresh=True)
        return user
    else:
        raise InvalidUsage.user_not_found()


@blueprint.route('/api/user', methods=('GET',))
@jwt_required
@marshal_with(user_schema)
def get_user():
    user = current_user
    # Not sure about this
    user.token = request.headers.environ['HTTP_AUTHORIZATION'].split('Token ')[1]
    return current_user


@blueprint.route('/api/user', methods=('PUT',))
@jwt_required
@use_kwargs(user_schema)
@marshal_with(user_schema)
def update_user(**kwargs):
    user = current_user
    # take in consideration the password
    password = kwargs.pop('password', None)
    if password:
        user.set_password(password)
    if 'updated_at' in kwargs:
        kwargs['updated_at'] = user.created_at.replace(tzinfo=None)
    user.update(**kwargs)
    return user


@blueprint.route('/api/user', methods=('DELETE',))
@jwt_required
def delete_user():
    user = current_user
    profile = user.profile
    if profile is not None:
        profile_id = profile.id
        article_ids = [row.id for row in
                       db.session.query(Article.id).filter(Article.author_id == profile_id)]
        # the user's articles, together with comments/favorites/tags on them
        delete_articles_cascade(article_ids)
        # comments the user left on other people's articles
        Comment.query.filter(Comment.author_id == profile_id).delete(synchronize_session=False)
        # favorites the user handed out
        db.session.execute(
            favoriter_assoc.delete().where(favoriter_assoc.c.favoriter == profile_id))
        # follow relations in both directions
        db.session.execute(followers_assoc.delete().where(
            (followers_assoc.c.follower == profile_id) |
            (followers_assoc.c.followed_by == profile_id)))
        db.session.execute(
            UserProfile.__table__.delete().where(UserProfile.id == profile_id))
    db.session.execute(User.__table__.delete().where(User.id == user.id))
    db.session.commit()
    return '', 200
