# coding: utf-8

import datetime
import uuid

import jwt
from flask import current_app, url_for

from conduit.exceptions import USER_ALREADY_REGISTERED
from conduit.user.models import User


def _register_user(testapp, **kwargs):
    return testapp.post_json(url_for("user.register_user"), {
        "user": {
            "username": "mo",
            "email": "mo@mo.mo",
            "password": "momo"
        }
    }, **kwargs)


def _legacy_token(user):
    now = datetime.datetime.utcnow()
    payload = {
        'identity': user.id,
        'fresh': True,
        'type': 'access',
        'jti': str(uuid.uuid4()),
        'iat': now,
        'nbf': now,
        'exp': now + datetime.timedelta(minutes=15),
    }
    token = jwt.encode(payload, current_app.config['SECRET_KEY'],
                       algorithm='HS256')
    return token.decode('utf-8') if not isinstance(token, str) else token


class TestAuthenticate:

    def test_register_user(self, testapp):
        resp = _register_user(testapp)
        assert resp.json['user']['email'] == 'mo@mo.mo'
        assert resp.json['user']['token'] != 'None'
        assert resp.json['user']['token'] != ''

    def test_user_login(self, testapp):
        _register_user(testapp)

        resp = testapp.post_json(url_for('user.login_user'), {'user': {
            'email': 'mo@mo.mo',
            'password': 'momo'
        }})

        assert resp.json['user']['email'] == 'mo@mo.mo'
        assert resp.json['user']['token'] != 'None'
        assert resp.json['user']['token'] != ''

    def test_get_user(self, testapp):
        resp = _register_user(testapp)
        token = str(resp.json['user']['token'])
        resp = testapp.get(url_for('user.get_user'), headers={
            'Authorization': 'Token {}'.format(token)
        })
        assert resp.json['user']['email'] == 'mo@mo.mo'
        assert resp.json['user']['token'] == token

    def test_register_already_registered_user(self, testapp):
        _register_user(testapp)
        resp = _register_user(testapp, expect_errors=True)
        assert resp.status_int == 422
        assert resp.json == USER_ALREADY_REGISTERED['message']

    def test_update_user(self, testapp):
        resp = _register_user(testapp)
        token = str(resp.json['user']['token'])
        resp = testapp.put_json(url_for('user.update_user'), {
            'user': {
                'email': 'meh@mo.mo',
                'bio': 'I\'m a simple man',
                'password': 'hmm'
            }
        }, headers={
            'Authorization': 'Token {}'.format(token)
        })
        assert resp.json['user']['bio'] == 'I\'m a simple man'
        assert resp.json['user']['email'] == 'meh@mo.mo'

    def test_password_change_revokes_existing_tokens(self, testapp):
        resp = _register_user(testapp)
        old_token = str(resp.json['user']['token'])
        resp = testapp.post_json(url_for('user.login_user'), {'user': {
            'email': 'mo@mo.mo',
            'password': 'momo'
        }})
        other_device_token = str(resp.json['user']['token'])

        resp = testapp.put_json(url_for('user.update_user'), {
            'user': {'password': 'new-password'}
        }, headers={
            'Authorization': 'Token {}'.format(old_token)
        })
        new_token = str(resp.json['user']['token'])

        for token in (old_token, other_device_token):
            resp = testapp.get(url_for('user.get_user'), headers={
                'Authorization': 'Token {}'.format(token)
            }, expect_errors=True)
            assert resp.status_int == 401

        resp = testapp.get(url_for('user.get_user'), headers={
            'Authorization': 'Token {}'.format(new_token)
        })
        assert resp.status_int == 200

    def test_logout_revokes_only_current_session(self, testapp):
        resp = _register_user(testapp)
        first_token = str(resp.json['user']['token'])
        resp = testapp.post_json(url_for('user.login_user'), {'user': {
            'email': 'mo@mo.mo',
            'password': 'momo'
        }})
        second_token = str(resp.json['user']['token'])

        resp = testapp.post(url_for('user.logout_user'), headers={
            'Authorization': 'Token {}'.format(first_token)
        })
        assert resp.status_int == 200

        resp = testapp.get(url_for('user.get_user'), headers={
            'Authorization': 'Token {}'.format(first_token)
        }, expect_errors=True)
        assert resp.status_int == 401

        resp = testapp.get(url_for('user.get_user'), headers={
            'Authorization': 'Token {}'.format(second_token)
        })
        assert resp.status_int == 200

    def test_existing_tokens_without_version_remain_valid(self, testapp):
        _register_user(testapp)
        user = User.query.filter_by(email='mo@mo.mo').first()
        token = _legacy_token(user)

        resp = testapp.get(url_for('user.get_user'), headers={
            'Authorization': 'Token {}'.format(token)
        })
        assert resp.status_int == 200
