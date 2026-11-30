# coding: utf-8

import datetime as dt

import pytest
from flask import url_for

from conduit.articles.models import (Article, Comment, Tags, favoriter_assoc,
                                     tag_assoc)
from conduit.cleanup import (DEFAULT_BATCH_SIZE, delete_article,
                             delete_user, purge_orphans)
from conduit.database import db
from conduit.profile.models import UserProfile, followers_assoc
from conduit.user.models import User

from .factories import UserFactory


def make_user(username):
    user = UserFactory(username=username,
                       email='{0}@example.com'.format(username))
    UserProfile(user).save()
    db.session.commit()
    return user


def make_article(profile, title):
    article = Article(profile, title, description='desc', body='body')
    article.save()
    return article


def insert_legacy_orphan(statement):
    """Execute an insert that violates a foreign key.

    Legacy rows were created before the cascade constraints existed, so the
    only way to reproduce that state is to disable the connection-level SQLite
    foreign-key check for the insert itself.
    """
    raw_connection = db.engine.raw_connection()
    try:
        cursor = raw_connection.cursor()
        cursor.execute('PRAGMA foreign_keys=OFF')
        compiled = statement.compile(db.engine)
        parameters = [compiled.params[key] for key in
                      compiled.positiontup] if compiled.positional else []
        cursor.execute(str(compiled), parameters)
        raw_connection.commit()
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.close()
    finally:
        raw_connection.close()


@pytest.mark.usefixtures('db')
class TestArticleDeletion:

    def test_comments_are_deleted_with_article(self):
        author = make_user('author')
        commenter = make_user('commenter')
        article = make_article(author.profile, 'title')
        Comment(article, commenter.profile, 'nice').save()
        Comment(article, author.profile, 'thanks').save()

        delete_article(article)

        assert db.session.query(Comment).count() == 0
        assert Article.query.get(article.id) is None

    def test_favorite_and_tag_links_are_deleted_with_article(self):
        author = make_user('author')
        fan = make_user('fan')
        article = make_article(author.profile, 'title')
        article.favourite(fan.profile)
        tag = Tags('python')
        tag.save()
        article.add_tag(tag)
        article.save()

        delete_article(article)

        assert db.session.execute(
            favoriter_assoc.select()).fetchall() == []
        assert db.session.execute(
            tag_assoc.select()).fetchall() == []
        # Tags themselves are shared vocabulary and must survive.
        assert Tags.query.count() == 1

    def test_deleting_one_article_keeps_other_articles_data(self):
        author = make_user('author')
        first = make_article(author.profile, 'first')
        second = make_article(author.profile, 'second')
        Comment(first, author.profile, 'one').save()
        Comment(second, author.profile, 'two').save()

        delete_article(first)

        remaining = Comment.query.all()
        assert len(remaining) == 1
        assert remaining[0].article_id == second.id

    def test_delete_uses_bulk_statements_without_loading_rows(self, monkeypatch):
        author = make_user('author')
        article = make_article(author.profile, 'title')
        Comment(article, author.profile, 'one').save()

        loaded = []
        original_all = db.session.query(Comment).__class__.all

        def counting_all(self, *args, **kwargs):
            loaded.append('all')
            return original_all(self, *args, **kwargs)

        monkeypatch.setattr(db.session.query(Comment).__class__,
                            'all', counting_all)

        delete_article(article)

        assert loaded == []
        assert db.session.query(Comment).count() == 0

    def test_batching_spans_more_than_one_batch(self):
        author = make_user('author')
        article = make_article(author.profile, 'title')
        for index in range(DEFAULT_BATCH_SIZE + 2):
            Comment(article, author.profile, 'body {0}'.format(index)).save(
                commit=False)
        db.session.commit()

        delete_article(article, batch_size=100)

        assert db.session.query(Comment).count() == 0
        assert Article.query.get(article.id) is None


@pytest.mark.usefixtures('db')
class TestUserDeletion:

    def test_user_articles_comments_and_favorites_are_removed(self):
        author = make_user('author')
        commenter = make_user('commenter')
        fan = make_user('fan')
        article = make_article(author.profile, 'title')
        Comment(article, commenter.profile, 'hello').save()
        Comment(article, author.profile, 'reply').save()
        article.favourite(fan.profile)
        article.save()

        delete_user(author)

        assert User.query.filter_by(username='author').count() == 0
        assert UserProfile.query.count() == 2
        assert Article.query.count() == 0
        # Both the author's own comments and comments on their articles go.
        assert Comment.query.count() == 0
        assert db.session.execute(favoriter_assoc.select()).fetchall() == []
        # Other users and their data remain in place.
        assert User.query.filter_by(username='commenter').count() == 1

    def test_follow_links_involving_the_user_are_removed(self):
        follower = make_user('follower')
        celebrity = make_user('celebrity')
        follower.profile.follow(celebrity.profile)
        follower.profile.save()

        delete_user(celebrity)

        assert db.session.execute(followers_assoc.select()).fetchall() == []
        assert User.query.filter_by(username='follower').count() == 1

    def test_re_registration_starts_with_clean_slate(self):
        author = make_user('author')
        make_article(author.profile, 'title')
        delete_user(author)

        reborn = UserFactory(username='author', email='author@example.com')
        UserProfile(reborn).save()
        db.session.commit()

        assert Article.query.filter_by(author_id=reborn.profile.id).count() == 0


@pytest.mark.usefixtures('db')
class TestOrphanPurge:

    def test_database_level_cascade_is_enforced(self):
        author = make_user('author')
        article = make_article(author.profile, 'title')
        Comment(article, author.profile, 'cascade-me').save()

        db.session.execute(
            Article.__table__.delete().where(
                Article.__table__.c.id == article.id))
        db.session.commit()

        assert Comment.query.count() == 0

    def test_orphaned_comments_are_purged(self):
        author = make_user('author')
        article = make_article(author.profile, 'title')
        Comment(article, author.profile, 'attached').save()

        # Insert rows pointing at ids that no article/profile will ever have,
        # mirroring the orphaned state the legacy bug left in production.
        ghost_article_id = Article.query.order_by(
            Article.id.desc()).first().id + 1000
        for index in range(2):
            insert_legacy_orphan(Comment.__table__.insert().values(
                body='orphan {0}'.format(index),
                author_id=author.profile.id,
                article_id=ghost_article_id + index,
                createdAt=dt.datetime.utcnow(),
                updatedAt=dt.datetime.utcnow()))
        assert Comment.query.count() == 3

        counts = purge_orphans()

        assert counts['comments'] == 2
        assert Comment.query.count() == 1
        assert Comment.query.first().body == 'attached'

    def test_orphaned_association_rows_are_purged(self):
        author = make_user('author')
        fan = make_user('fan')
        article = make_article(author.profile, 'title')
        article.favourite(fan.profile)
        article.save()
        ghost_article_id = article.id + 1000
        insert_legacy_orphan(favoriter_assoc.insert().values(
            favoriter=fan.profile.id, favorited_article=ghost_article_id))
        assert len(db.session.execute(
            favoriter_assoc.select()).fetchall()) == 2

        counts = purge_orphans()

        assert counts['favorites'] == 1
        remaining = db.session.execute(favoriter_assoc.select()).fetchall()
        assert len(remaining) == 1
        assert remaining[0].favorited_article == article.id

    def test_purge_is_idempotent_and_keeps_live_rows(self):
        author = make_user('author')
        article = make_article(author.profile, 'title')
        Comment(article, author.profile, 'live').save()

        first_run = purge_orphans()
        second_run = purge_orphans()

        assert sum(first_run.values()) == 0
        assert second_run == first_run
        assert Comment.query.count() == 1

    def test_orphan_purge_runs_in_batches(self):
        author = make_user('author')
        article = make_article(author.profile, 'title')
        ghost_article_id = article.id + 1000
        for index in range(5):
            insert_legacy_orphan(Comment.__table__.insert().values(
                body='orphan {0}'.format(index),
                author_id=author.profile.id,
                article_id=ghost_article_id + index,
                createdAt=dt.datetime.utcnow(),
                updatedAt=dt.datetime.utcnow()))

        counts = purge_orphans(batch_size=2)

        assert counts['comments'] == 5
        assert Comment.query.count() == 0


class TestDeleteEndpoints:

    def _login(self, testapp, user):
        resp = testapp.post_json(url_for('user.login_user'), {'user': {
            'email': user.email,
            'password': 'myprecious'
        }})
        return str(resp.json['user']['token'])

    def test_article_delete_endpoint_cascades(self, testapp, user):
        user = user.get()
        token = self._login(testapp, user)
        resp = testapp.post_json(url_for('articles.make_article'), {
            'article': {
                'title': 'How to train your dragon',
                'description': 'Ever wonder how?',
                'body': 'You have to believe'
            }
        }, headers={'Authorization': 'Token {0}'.format(token)})
        slug = resp.json['article']['slug']
        testapp.post_json(
            url_for('articles.make_comment_on_article', slug=slug),
            {'comment': {'body': 'nice'}},
            headers={'Authorization': 'Token {0}'.format(token)})

        testapp.delete(url_for('articles.delete_article', slug=slug),
                       headers={'Authorization': 'Token {0}'.format(token)})

        assert Article.query.count() == 0
        assert Comment.query.count() == 0

    def test_article_delete_unknown_slug_returns_404(self, testapp, user):
        user = user.get()
        token = self._login(testapp, user)
        resp = testapp.delete(
            url_for('articles.delete_article', slug='missing-slug'),
            headers={'Authorization': 'Token {0}'.format(token)},
            expect_errors=True)
        assert resp.status_int == 404

    def test_user_delete_endpoint_cascades(self, testapp, user):
        user = user.get()
        token = self._login(testapp, user)
        testapp.post_json(url_for('articles.make_article'), {
            'article': {
                'title': 'How to train your dragon',
                'description': 'Ever wonder how?',
                'body': 'You have to believe'
            }
        }, headers={'Authorization': 'Token {0}'.format(token)})

        resp = testapp.delete(
            url_for('user.delete_user'),
            headers={'Authorization': 'Token {0}'.format(token)})

        assert resp.status_int == 200
        assert User.query.count() == 0
        assert UserProfile.query.count() == 0
        assert Article.query.count() == 0
