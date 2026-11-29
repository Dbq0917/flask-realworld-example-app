# coding: utf-8

import datetime as dt

from sqlalchemy.exc import IntegrityError
from flask_jwt_extended import current_user
from slugify import slugify

from conduit.database import (Model, SurrogatePK, db, Column,
                              reference_col, relationship)
from conduit.profile.models import UserProfile  # noqa: F401 (used by relationship strings)

favoriter_assoc = db.Table(
    "favoritor_assoc",
    db.Column("favoriter", db.Integer, db.ForeignKey("userprofile.id")),
    db.Column("favorited_article", db.Integer, db.ForeignKey("article.id")),
    db.UniqueConstraint("favoriter", "favorited_article",
                        name="uq_favoritor_favorited_article"),
    db.Index("ix_favoritor_assoc_article", "favorited_article"))

tag_assoc = db.Table("tag_assoc",
                     db.Column("tag", db.Integer, db.ForeignKey("tags.id")),
                     db.Column("article", db.Integer, db.ForeignKey("article.id")))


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
    author_id = reference_col('userprofile', nullable=False)
    author = relationship('UserProfile', backref=db.backref('comments'))
    article_id = reference_col('article', nullable=False)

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
    author_id = reference_col('userprofile', nullable=False)
    author = relationship('UserProfile', backref=db.backref('articles'))
    favoriters = relationship(
        'UserProfile',
        secondary=favoriter_assoc,
        backref='favorites',
        lazy='dynamic')

    tagList = relationship(
        'Tags', secondary=tag_assoc, backref='articles')

    comments = relationship('Comment', backref=db.backref('article'), lazy='dynamic')

    def __init__(self, author, title, body, description, slug=None, **kwargs):
        db.Model.__init__(self, author=author, title=title, description=description, body=body,
                          slug=slug or slugify(title), **kwargs)

    def favourite(self, profile):
        if self.is_favourite(profile):
            return False
        db.session.execute(
            favoriter_assoc.insert().values(
                favoriter=profile.id,
                favorited_article=self.id))
        try:
            db.session.commit()
        except IntegrityError:
            # A concurrent request already inserted the same (profile, article)
            # pair; the unique constraint makes that a no-op instead of a 500.
            db.session.rollback()
            return False
        return True

    def unfavourite(self, profile):
        result = db.session.execute(
            favoriter_assoc.delete().where(
                (favoriter_assoc.c.favoriter == profile.id) &
                (favoriter_assoc.c.favorited_article == self.id)))
        db.session.commit()
        return result.rowcount > 0

    def is_favourite(self, profile):
        return bool(db.session.query(favoriter_assoc).filter(
            favoriter_assoc.c.favoriter == profile.id,
            favoriter_assoc.c.favorited_article == self.id).first())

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
        return db.session.query(favoriter_assoc).filter(
            favoriter_assoc.c.favorited_article == self.id).count()

    @property
    def favorited(self):
        if current_user:
            profile = current_user.profile
            return self.is_favourite(profile)
        return False
