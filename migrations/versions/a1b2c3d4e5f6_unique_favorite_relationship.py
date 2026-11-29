"""Make the favoriter relationship one row per (user, article)

Revision ID: a1b2c3d4e5f6
Revises:
Create Date: 2026-11-30 00:00:00.000000
"""
import sqlalchemy as sa
from alembic import op

revision = 'a1b2c3d4e5f6'
down_revision = None
branch_labels = None
depends_on = None

TABLE = 'favoritor_assoc'
UNIQUE_NAME = 'uq_favoritor_favorited_article'
INDEX_NAME = 'ix_favoritor_assoc_article'


def _dedupe(bind):
    """Collapse duplicate (favoriter, favorited_article) rows.

    Database-agnostic: find the duplicated pairs, delete every row for each
    pair, then re-insert a single row. Runs before the unique constraint is
    created so the constraint is applied to already-clean data.
    """
    pairs = bind.execute(
        sa.text(
            'SELECT favoriter, favorited_article FROM {0} '
            'GROUP BY favoriter, favorited_article HAVING COUNT(*) > 1'.format(TABLE))
    ).fetchall()
    for favoriter, favorited_article in pairs:
        bind.execute(
            sa.text('DELETE FROM {0} WHERE favoriter = :f AND favorited_article = :a'.format(TABLE)),
            {'f': favoriter, 'a': favorited_article})
        bind.execute(
            sa.text('INSERT INTO {0} (favoriter, favorited_article) VALUES (:f, :a)'.format(TABLE)),
            {'f': favoriter, 'a': favorited_article})


def upgrade():
    bind = op.get_bind()
    _dedupe(bind)

    if bind.dialect.name == 'sqlite':
        # SQLite cannot ALTER a table to add a constraint; batch mode rebuilds
        # the table with the new constraint via copy-and-move.
        with op.batch_alter_table(TABLE) as batch_op:
            batch_op.create_unique_constraint(
                UNIQUE_NAME, ['favoriter', 'favorited_article'])
            batch_op.create_index(INDEX_NAME, ['favorited_article'])
    else:
        op.create_unique_constraint(
            UNIQUE_NAME, TABLE, ['favoriter', 'favorited_article'])
        op.create_index(INDEX_NAME, TABLE, ['favorited_article'])


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite':
        with op.batch_alter_table(TABLE) as batch_op:
            batch_op.drop_index(INDEX_NAME)
            batch_op.drop_constraint(UNIQUE_NAME, type_='unique')
    else:
        op.drop_index(INDEX_NAME, table_name=TABLE)
        op.drop_constraint(UNIQUE_NAME, TABLE, type_='unique')
