# coding: utf-8

from flask import url_for
from sqlalchemy import event

from conduit.articles.models import Article, Comment, favoriter_assoc, tag_assoc
from conduit.database import db as _db
from conduit.profile.models import UserProfile
from conduit.user.models import User

from .factories import UserFactory


def _make_user(db):
    user = UserFactory(password='myprecious')
    UserProfile(user).save()
    db.session.commit()
    return user


def _login(testapp, user):
    resp = testapp.post_json(url_for('user.login_user'), {'user': {
        'email': user.email,
        'password': 'myprecious'
    }})
    return {'Authorization': 'Token {}'.format(str(resp.json['user']['token']))}


def _make_article(testapp, headers, title='How to train your dragon'):
    resp = testapp.post_json(url_for('articles.make_article'), {
        'article': {
            'title': title,
            'description': 'Ever wonder how?',
            'body': 'You have to believe',
            'tagList': ['dragons']
        }
    }, headers=headers)
    return resp.json['article']['slug']


def _make_comment(testapp, headers, slug, body='nice article'):
    resp = testapp.post_json(url_for('articles.make_comment_on_article', slug=slug), {
        'comment': {'body': body}
    }, headers=headers)
    return resp.json['comment']['id']


class TestDeleteArticle:

    def test_delete_article_removes_comments_and_favorites(self, testapp, db):
        author = _make_user(db)
        reader = _make_user(db)
        author_headers = _login(testapp, author)
        reader_headers = _login(testapp, reader)
        slug = _make_article(testapp, author_headers)
        _make_comment(testapp, reader_headers, slug)
        _make_comment(testapp, author_headers, slug)
        testapp.post(url_for('articles.favorite_an_article', slug=slug),
                     headers=reader_headers)
        assert Comment.query.count() == 2
        assert _db.session.query(favoriter_assoc).count() == 1
        assert _db.session.query(tag_assoc).count() == 1

        resp = testapp.delete(url_for('articles.delete_article', slug=slug),
                              headers=author_headers)
        assert resp.status_code == 200
        assert Article.query.count() == 0
        assert Comment.query.count() == 0
        assert _db.session.query(favoriter_assoc).count() == 0
        assert _db.session.query(tag_assoc).count() == 0
        # comments of the deleted article are no longer readable either
        testapp.get(url_for('articles.get_comments', slug=slug), status=404)

    def test_delete_article_does_not_load_comments(self, testapp, db):
        author = _make_user(db)
        headers = _login(testapp, author)
        slug = _make_article(testapp, headers)
        for _ in range(5):
            _make_comment(testapp, headers, slug)

        statements = []

        def recorder(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(_db.engine, 'before_cursor_execute', recorder)
        try:
            resp = testapp.delete(url_for('articles.delete_article', slug=slug),
                                  headers=headers)
        finally:
            event.remove(_db.engine, 'before_cursor_execute', recorder)
        assert resp.status_code == 200
        comment_selects = [s for s in statements
                           if s.lstrip().upper().startswith('SELECT')
                           and 'comment' in s.lower()]
        assert comment_selects == []
        assert Comment.query.count() == 0

    def test_delete_missing_article_returns_404(self, testapp, db):
        author = _make_user(db)
        headers = _login(testapp, author)
        testapp.delete(url_for('articles.delete_article', slug='no-such-article'),
                       headers=headers, status=404)


class TestDeleteUser:

    def test_delete_user_removes_all_dependents(self, testapp, db):
        author = _make_user(db)
        other = _make_user(db)
        author_id = author.id
        other_id = other.id
        author_headers = _login(testapp, author)
        other_headers = _login(testapp, other)

        # author's own article with comments and a favorite from other
        slug = _make_article(testapp, author_headers)
        _make_comment(testapp, other_headers, slug)
        _make_comment(testapp, author_headers, slug)
        testapp.post(url_for('articles.favorite_an_article', slug=slug),
                     headers=other_headers)

        # other's article: author commented on it and favorited it
        other_slug = _make_article(testapp, other_headers, title='other article')
        _make_comment(testapp, author_headers, other_slug)
        testapp.post(url_for('articles.favorite_an_article', slug=other_slug),
                     headers=author_headers)

        resp = testapp.delete(url_for('user.delete_user'), headers=author_headers)
        assert resp.status_code == 200

        assert User.query.filter_by(id=author_id).count() == 0
        assert UserProfile.query.filter_by(user_id=author_id).count() == 0
        # author's article is gone, together with everything attached to it
        assert Article.query.filter_by(slug=slug).count() == 0
        assert Comment.query.count() == 0
        assert _db.session.query(favoriter_assoc).count() == 0
        # the other user and their article are untouched
        assert User.query.filter_by(id=other_id).count() == 1
        assert Article.query.filter_by(slug=other_slug).count() == 1

    def test_delete_user_requires_auth(self, testapp, db):
        testapp.delete(url_for('user.delete_user'), status=401)


class TestCleanOrphans:

    def test_clean_orphans_removes_dangling_rows(self, app, db):
        user = _make_user(db)
        profile_id = user.profile.id
        article = Article(user.profile, 'real article', 'body', 'desc').save()
        Comment(article, user.profile, 'real comment').save()
        _db.session.execute(favoriter_assoc.insert().values(
            favoriter=profile_id, favorited_article=article.id))
        _db.session.commit()

        # pre-existing orphans: rows pointing at parents that no longer exist
        _db.session.execute(
            "INSERT INTO comment (body, createdAt, updatedAt, author_id, article_id)"
            " VALUES ('ghost', '2020-01-01', '2020-01-01', :pid, 999999)",
            {'pid': profile_id})
        _db.session.execute(
            "INSERT INTO comment (body, createdAt, updatedAt, author_id, article_id)"
            " VALUES ('ghost2', '2020-01-01', '2020-01-01', 999999, :aid)",
            {'aid': article.id})
        _db.session.execute(
            "INSERT INTO article (slug, title, description, createdAt, updatedAt, author_id)"
            " VALUES ('ghost-article', 't', 'd', '2020-01-01', '2020-01-01', 999999)")
        _db.session.execute(
            "INSERT INTO favoritor_assoc (favoriter, favorited_article)"
            " VALUES (999999, :aid)", {'aid': article.id})
        _db.session.execute(
            "INSERT INTO favoritor_assoc (favoriter, favorited_article)"
            " VALUES (:pid, 999999)", {'pid': profile_id})
        _db.session.commit()
        assert Comment.query.count() == 3
        assert Article.query.count() == 2

        result = app.test_cli_runner().invoke(args=['clean-orphans', '--batch-size', '1'])
        assert result.exit_code == 0, result.output

        # only the legit rows survive
        assert Comment.query.count() == 1
        assert Article.query.count() == 1
        favorites = _db.session.query(favoriter_assoc).all()
        assert favorites == [(profile_id, article.id)]

        # idempotent: a second run finds nothing
        result = app.test_cli_runner().invoke(args=['clean-orphans'])
        assert result.exit_code == 0
        assert 'Removed 0' in result.output
