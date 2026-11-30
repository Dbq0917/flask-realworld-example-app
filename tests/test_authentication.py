# coding: utf-8

import jwt as pyjwt
from sqlalchemy import event

from flask import url_for
from conduit.database import db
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


def _login_user(testapp, password='momo'):
    return testapp.post_json(url_for('user.login_user'), {'user': {
        'email': 'mo@mo.mo',
        'password': password
    }})


def _auth(token):
    return {'Authorization': 'Token {}'.format(token)}


class TestAuthenticate:

    def test_register_user(self, testapp):
        resp = _register_user(testapp)
        assert resp.json['user']['email'] == 'mo@mo.mo'
        assert resp.json['user']['token'] != 'None'
        assert resp.json['user']['token'] != ''

    def test_user_login(self, testapp):
        _register_user(testapp)

        resp = _login_user(testapp)

        assert resp.json['user']['email'] == 'mo@mo.mo'
        assert resp.json['user']['token'] != 'None'
        assert resp.json['user']['token'] != ''

    def test_get_user(self, testapp):
        resp = _register_user(testapp)
        token = str(resp.json['user']['token'])
        resp = testapp.get(url_for('user.get_user'), headers=_auth(token))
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
        }, headers=_auth(token))
        assert resp.json['user']['bio'] == "I'm a simple man"
        assert resp.json['user']['email'] == 'meh@mo.mo'

    def test_logout_revokes_only_that_token(self, testapp):
        token_one = str(_register_user(testapp).json['user']['token'])
        token_two = str(_login_user(testapp).json['user']['token'])

        resp = testapp.post_json(url_for('user.logout_user'), {},
                                 headers=_auth(token_one))
        assert resp.status_int == 200

        revoked = testapp.get(url_for('user.get_user'),
                              headers=_auth(token_one), expect_errors=True)
        assert revoked.status_int == 401

        # Other sessions of the same user stay logged in.
        still_valid = testapp.get(url_for('user.get_user'),
                                  headers=_auth(token_two))
        assert still_valid.status_int == 200

    def test_password_change_revokes_existing_tokens(self, testapp):
        old_token = str(_register_user(testapp).json['user']['token'])

        resp = testapp.put_json(url_for('user.update_user'), {
            'user': {'password': 'hmm'}
        }, headers=_auth(old_token))
        new_token = str(resp.json['user']['token'])
        assert new_token
        assert new_token != old_token

        revoked = testapp.get(url_for('user.get_user'),
                              headers=_auth(old_token), expect_errors=True)
        assert revoked.status_int == 401

        # The client that changed the password keeps a working session.
        current = testapp.get(url_for('user.get_user'),
                              headers=_auth(new_token))
        assert current.status_int == 200

        # Other devices have to authenticate with the new password.
        old_login = testapp.post_json(url_for('user.login_user'), {'user': {
            'email': 'mo@mo.mo', 'password': 'momo'
        }}, expect_errors=True)
        assert old_login.status_int == 404
        assert _login_user(testapp, password='hmm').status_int == 200

    def test_legacy_token_without_version_claim_keeps_working(self, testapp, app):
        _register_user(testapp)
        with app.app_context():
            user = User.query.filter_by(email='mo@mo.mo').first()
            legacy_token = pyjwt.encode(
                {
                    'identity': user.id,
                    'type': 'access',
                    'fresh': False,
                    'jti': 'legacy-jti',
                    'nbf': 0,
                    'iat': 0,
                    'exp': 9999999999,
                },
                app.config['SECRET_KEY'],
                algorithm='HS256',
            )
            if isinstance(legacy_token, bytes):
                legacy_token = legacy_token.decode()

        resp = testapp.get(url_for('user.get_user'),
                           headers=_auth(legacy_token))
        assert resp.status_int == 200

    def test_protected_request_adds_no_extra_database_query(self, testapp, app):
        token = str(_register_user(testapp).json['user']['token'])
        statements = []

        @event.listens_for(db.engine, 'before_cursor_execute')
        def count_queries(conn, cursor, statement, params, context, executemany):
            statements.append(statement)

        with app.app_context():
            resp = testapp.get(url_for('user.get_user'), headers=_auth(token))
        assert resp.status_int == 200
        selects = [s for s in statements
                   if s.lstrip().lower().startswith('select')]
        assert len(selects) == 1

        testapp.post_json(url_for('user.logout_user'), {}, headers=_auth(token))
        statements.clear()
        with app.app_context():
            revoked = testapp.get(url_for('user.get_user'),
                                  headers=_auth(token), expect_errors=True)
        assert revoked.status_int == 401
        assert statements == []
