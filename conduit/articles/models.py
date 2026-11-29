# coding: utf-8

import datetime as dt

from flask_jwt_extended import current_user
from slugify import slugify

from conduit.database import (Model, SurrogatePK, db, Column,
                              reference_col, relationship)
from conduit.profile.models import UserProfile

favoriter_assoc = db.Table("favoritor_assoc",
                           db.Column("favoriter", db.Integer,
                                     db.ForeignKey("userprofile.id", ondelete="CASCADE")),
                           db.Column("favorited_article", db.Integer,
                                     db.ForeignKey("article.id", ondelete="CASCADE")))

tag_assoc = db.Table("tag_assoc",
                     db.Column("tag", db.Integer,
                               db.ForeignKey("tags.id", ondelete="CASCADE")),
                     db.Column("article", db.Integer,
                               db.ForeignKey("article.id", ondelete="CASCADE")))


class Tags(Model):
    __tablename__ = 'tags'

    id = db.Column(db.Integer, primary_key=True)
    tagname = db.Column(db.String(100))

    def __init__(self, tagname):
        db.Model.__init__(self, tagname=tagname)

    def __repr__(self):
        return self.tagname


class Comment(Model, SurrogatePK):
    __tablename__ = 'comment'

    id = db.Column(db.Integer, primary_key=True)
    body = Column(db.Text)
    createdAt = Column(db.DateTime, nullable=False, default=dt.datetime.utcnow)
    updatedAt = Column(db.DateTime, nullable=False, default=dt.datetime.utcnow)
    author_id = reference_col('userprofile', nullable=False, ondelete='CASCADE')
    author = relationship('UserProfile', backref=db.backref('comments', passive_deletes=True))
    article_id = reference_col('article', nullable=False, ondelete='CASCADE')

    def __init__(self, article, author, body, **kwargs):
        db.Model.__init__(self, author=author, body=body, article=article, **kwargs)


class Article(SurrogatePK, Model):
    __tablename__ = 'article'

    id = db.Column(db.Integer, primary_key=True)
    slug = Column(db.Text, unique=True)
    title = Column(db.String(100), nullable=False)
    description = Column(db.Text, nullable=False)
    body = Column(db.Text)
    createdAt = Column(db.DateTime, nullable=False, default=dt.datetime.utcnow)
    updatedAt = Column(db.DateTime, nullable=False, default=dt.datetime.utcnow)
    author_id = reference_col('userprofile', nullable=False, ondelete='CASCADE')
    author = relationship('UserProfile', backref=db.backref('articles', passive_deletes=True))
    favoriters = relationship(
        'UserProfile',
        secondary=favoriter_assoc,
        backref=db.backref('favorites', passive_deletes=True),
        lazy='dynamic',
        passive_deletes=True)

    tagList = relationship(
        'Tags', secondary=tag_assoc, backref='articles')

    comments = relationship('Comment', backref=db.backref('article'), lazy='dynamic',
                            passive_deletes=True)

    def __init__(self, author, title, body, description, slug=None, **kwargs):
        db.Model.__init__(self, author=author, title=title, description=description, body=body,
                          slug=slug or slugify(title), **kwargs)

    def favourite(self, profile):
        if not self.is_favourite(profile):
            self.favoriters.append(profile)
            return True
        return False

    def unfavourite(self, profile):
        if self.is_favourite(profile):
            self.favoriters.remove(profile)
            return True
        return False

    def is_favourite(self, profile):
        return bool(self.query.filter(favoriter_assoc.c.favoriter == profile.id).count())

    def add_tag(self, tag):
        if tag not in self.tagList:
            self.tagList.append(tag)
            return True
        return False

    def remove_tag(self, tag):
        if tag in self.tagList:
            self.tagList.remove(tag)
            return True
        return False

    @property
    def favoritesCount(self):
        return len(self.favoriters.all())

    @property
    def favorited(self):
        if current_user:
            profile = current_user.profile
            return self.query.join(Article.favoriters).filter(UserProfile.id == profile.id).count() == 1
        return False


def delete_articles_cascade(article_ids):
    """Bulk-delete articles together with every row that depends on them.

    Uses set-based DELETE statements only: dependent rows (comments,
    favorites, tag associations) are never loaded into memory, and the
    whole cascade is a constant number of statements that can be committed
    as one short transaction.
    """
    ids = list(article_ids)
    if not ids:
        return
    Comment.query.filter(Comment.article_id.in_(ids)).delete(synchronize_session=False)
    db.session.execute(
        favoriter_assoc.delete().where(favoriter_assoc.c.favorited_article.in_(ids)))
    db.session.execute(tag_assoc.delete().where(tag_assoc.c.article.in_(ids)))
    db.session.execute(Article.__table__.delete().where(Article.id.in_(ids)))
