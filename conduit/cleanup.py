# coding: utf-8
"""Bulk deletion helpers for dependent data.

Deletions are expressed as standalone DELETE statements executed in small
batches, each committed in its own transaction. Rows are never loaded into the
ORM session, so deleting an article or a user stays cheap in memory and never
holds one long-running transaction open regardless of how many dependent rows
exist.
"""
from sqlalchemy import exists, select

from conduit.articles.models import (Article, Comment, Tags, favoriter_assoc,
                                     tag_assoc)
from conduit.database import db
from conduit.profile.models import UserProfile, followers_assoc
from conduit.user.models import User

# Keep every individual statement/transaction short so locks are released
# between batches instead of being held for the whole deletion.
DEFAULT_BATCH_SIZE = 1000


def _delete_in_batches(statement, batch_size):
    """Run a DELETE repeatedly until no row is affected.

    Each iteration is committed separately, which splits the work into many
    short transactions. Returns the total number of deleted rows.
    """
    total_deleted = 0
    while True:
        deleted = db.session.execute(
            statement.execution_options(
                synchronize_session=False)).rowcount
        db.session.commit()
        if not deleted:
            return total_deleted
        total_deleted += deleted
        if deleted < batch_size:
            return total_deleted


def _delete_assoc_in_batches(statement, table, column, batch_size):
    """Delete association rows in FK-watermarked batches.

    Association tables have no surrogate id, so batching is driven by distinct
    values of the referenced foreign-key column.
    """
    total_deleted = 0
    last_value = None
    while True:
        query = select([column]).distinct().order_by(column).limit(batch_size)
        if last_value is not None:
            query = query.where(column > last_value)
        values = [row[0] for row in db.session.execute(query)]
        if not values:
            return total_deleted
        last_value = values[-1]
        deleted = db.session.execute(
            statement.where(column.in_(values)).execution_options(
                synchronize_session=False)).rowcount
        db.session.commit()
        total_deleted += deleted
        if len(values) < batch_size:
            return total_deleted


def _batched_delete(table, condition, batch_size=DEFAULT_BATCH_SIZE):
    """Delete rows matching ``condition`` in id-bounded batches.

    A monotonically increasing id watermark keeps every statement confined to
    a small index range instead of rescanning the whole table each time.
    """
    total_deleted = 0
    last_id = 0
    while True:
        batch_ids = [row[0] for row in db.session.execute(
            select([table.c.id]).where(
                (table.c.id > last_id) & condition
            ).order_by(table.c.id).limit(batch_size))]
        if not batch_ids:
            return total_deleted
        last_id = batch_ids[-1]
        statement = table.delete().where(
            table.c.id.in_(batch_ids))
        deleted = db.session.execute(
            statement.execution_options(
                synchronize_session=False)).rowcount
        db.session.commit()
        total_deleted += deleted
        if deleted < batch_size:
            return total_deleted


def delete_article_dependents(article_id, batch_size=DEFAULT_BATCH_SIZE):
    """Delete every row that belongs to a single article.

    Comments, favorite links and tag links are removed with bulk DELETE
    statements; nothing is loaded into memory.
    """
    deleted = _batched_delete(
        Comment.__table__,
        Comment.__table__.c.article_id == article_id,
        batch_size)
    deleted += _delete_in_batches(
        favoriter_assoc.delete().where(
            favoriter_assoc.c.favorited_article == article_id),
        batch_size)
    deleted += _delete_in_batches(
        tag_assoc.delete().where(tag_assoc.c.article == article_id),
        batch_size)
    return deleted


def delete_article(article, batch_size=DEFAULT_BATCH_SIZE):
    """Delete an article together with all of its dependent rows."""
    article_id = article.id
    delete_article_dependents(article_id, batch_size)
    db.session.delete(article)
    db.session.commit()
    return article_id


def delete_profile_dependents(profile_id, batch_size=DEFAULT_BATCH_SIZE):
    """Delete comments, favorites and follows owned by one profile."""
    deleted = _batched_delete(
        Comment.__table__,
        Comment.__table__.c.author_id == profile_id,
        batch_size)
    deleted += _delete_in_batches(
        favoriter_assoc.delete().where(
            favoriter_assoc.c.favoriter == profile_id),
        batch_size)
    deleted += _delete_in_batches(
        followers_assoc.delete().where(
            (followers_assoc.c.follower == profile_id)
            | (followers_assoc.c.followed_by == profile_id)),
        batch_size)
    return deleted


def delete_user(user, batch_size=DEFAULT_BATCH_SIZE):
    """Delete a user and every piece of data attached to them.

    The user's articles are removed first (each carrying its own comments and
    links), then the profile-level rows, finally the user itself. Every step is
    a short committed transaction.
    """
    profile = user.profile
    profile_id = profile.id

    article_ids = [row[0] for row in db.session.execute(
        select([Article.__table__.c.id]).where(
            Article.__table__.c.author_id == profile_id))]
    for article_id in article_ids:
        delete_article_dependents(article_id, batch_size)
    _batched_delete(
        Article.__table__,
        Article.__table__.c.author_id == profile_id,
        batch_size)

    delete_profile_dependents(profile_id, batch_size)
    _batched_delete(
        UserProfile.__table__,
        UserProfile.__table__.c.id == profile_id,
        batch_size)

    db.session.delete(user)
    db.session.commit()
    return user.id


def purge_orphans(batch_size=DEFAULT_BATCH_SIZE):
    """Remove pre-existing rows whose parent no longer exists.

    This repairs data orphaned before cascading deletes were in place. It is
    safe to run repeatedly: once no orphans remain every statement deletes
    zero rows and the function returns.
    """
    comment_table = Comment.__table__
    article_table = Article.__table__
    profile_table = UserProfile.__table__
    user_table = User.__table__

    orphan_comments = ~exists().where(
        article_table.c.id == comment_table.c.article_id)
    orphan_comment_authors = ~exists().where(
        profile_table.c.id == comment_table.c.author_id)
    orphan_articles = ~exists().where(
        profile_table.c.id == article_table.c.author_id)
    orphan_profiles = ~exists().where(
        user_table.c.id == profile_table.c.user_id)

    counts = {}
    # Comments first: they reference both an article and an author.
    counts['comments'] = _batched_delete(
        comment_table, orphan_comments, batch_size)
    counts['comments'] += _batched_delete(
        comment_table, orphan_comment_authors, batch_size)

    counts['favorites'] = _delete_assoc_in_batches(
        favoriter_assoc.delete().where(~exists().where(
            article_table.c.id == favoriter_assoc.c.favorited_article)),
        favoriter_assoc, favoriter_assoc.c.favorited_article, batch_size)
    counts['favorites'] += _delete_assoc_in_batches(
        favoriter_assoc.delete().where(~exists().where(
            profile_table.c.id == favoriter_assoc.c.favoriter)),
        favoriter_assoc, favoriter_assoc.c.favoriter, batch_size)

    counts['article_tags'] = _delete_assoc_in_batches(
        tag_assoc.delete().where(~exists().where(
            article_table.c.id == tag_assoc.c.article)),
        tag_assoc, tag_assoc.c.article, batch_size)
    counts['article_tags'] += _delete_assoc_in_batches(
        tag_assoc.delete().where(~exists().where(
            Tags.__table__.c.id == tag_assoc.c.tag)),
        tag_assoc, tag_assoc.c.tag, batch_size)

    counts['follows'] = _delete_assoc_in_batches(
        followers_assoc.delete().where(~exists().where(
            profile_table.c.id == followers_assoc.c.follower)),
        followers_assoc, followers_assoc.c.follower, batch_size)
    counts['follows'] += _delete_assoc_in_batches(
        followers_assoc.delete().where(~exists().where(
            profile_table.c.id == followers_assoc.c.followed_by)),
        followers_assoc, followers_assoc.c.followed_by, batch_size)

    counts['articles'] = _batched_delete(
        article_table, orphan_articles, batch_size)
    counts['profiles'] = _batched_delete(
        profile_table, orphan_profiles, batch_size)
    return counts
