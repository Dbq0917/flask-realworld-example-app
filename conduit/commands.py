# -*- coding: utf-8 -*-
"""Click commands."""
import os
from glob import glob
from subprocess import call

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import text
from werkzeug.exceptions import MethodNotAllowed, NotFound

from conduit.database import db

HERE = os.path.abspath(os.path.dirname(__file__))
PROJECT_ROOT = os.path.join(HERE, os.pardir)
TEST_PATH = os.path.join(PROJECT_ROOT, 'tests')

# Orphaned rows left behind by deletes that did not cascade. Parents are
# listed before their dependents so that rows orphaned by an earlier step
# of the same sweep are caught as well.
# (table, own pk column or None, fk column, parent table, parent pk column)
ORPHAN_CHECKS = (
    ('userprofile', 'id', 'user_id', 'users', 'id'),
    ('article', 'id', 'author_id', 'userprofile', 'id'),
    ('comment', 'id', 'article_id', 'article', 'id'),
    ('comment', 'id', 'author_id', 'userprofile', 'id'),
    ('favoritor_assoc', None, 'favoriter', 'userprofile', 'id'),
    ('favoritor_assoc', None, 'favorited_article', 'article', 'id'),
    ('tag_assoc', None, 'article', 'article', 'id'),
    ('tag_assoc', None, 'tag', 'tags', 'id'),
    ('followers_assoc', None, 'follower', 'userprofile', 'id'),
    ('followers_assoc', None, 'followed_by', 'userprofile', 'id'),
)


def _delete_orphaned(table, pk_column, fk_column, parent_table, parent_column, batch_size):
    """Delete rows of ``table`` whose foreign key no longer matches a parent.

    Deletes in batches, committing after every batch, so the sweep never
    holds one long transaction. Returns the number of rows removed.
    """
    orphan_cond = (
        '{fk} NOT IN (SELECT {parent_pk} FROM {parent_table})'.format(
            fk=fk_column, parent_pk=parent_column, parent_table=parent_table))
    if pk_column:
        delete_sql = (
            'DELETE FROM {table} WHERE {pk} IN ('
            'SELECT {pk} FROM {table} WHERE {cond} LIMIT :batch_size)'.format(
                table=table, pk=pk_column, cond=orphan_cond))
    else:
        # association tables have no surrogate key; batch on the fk values
        delete_sql = (
            'DELETE FROM {table} WHERE {fk} IN ('
            'SELECT {fk} FROM {table} WHERE {cond} LIMIT :batch_size)'.format(
                table=table, fk=fk_column, cond=orphan_cond))
    removed = 0
    while True:
        result = db.session.execute(text(delete_sql), {'batch_size': batch_size})
        db.session.commit()
        if not result.rowcount:
            break
        removed += result.rowcount
    return removed


@click.command()
@click.option('--batch-size', default=1000, show_default=True,
              help='Maximum number of rows deleted per transaction.')
@with_appcontext
def clean_orphans(batch_size):
    """Remove orphaned rows (comments, articles, associations) whose parent
    record no longer exists."""
    total = 0
    while True:
        removed = sum(_delete_orphaned(table, pk, fk, parent, parent_pk, batch_size)
                      for table, pk, fk, parent, parent_pk in ORPHAN_CHECKS)
        total += removed
        if not removed:
            break
    click.echo('Removed {} orphaned row(s).'.format(total))


@click.command()
def test():
    """Run the tests."""
    import pytest
    rv = pytest.main([TEST_PATH, '--verbose'])
    exit(rv)


@click.command()
@click.option('-f', '--fix-imports', default=False, is_flag=True,
              help='Fix imports using isort, before linting')
def lint(fix_imports):
    """Lint and check code style with flake8 and isort."""
    skip = ['requirements']
    root_files = glob('*.py')
    root_directories = [
        name for name in next(os.walk('.'))[1] if not name.startswith('.')]
    files_and_directories = [
        arg for arg in root_files + root_directories if arg not in skip]

    def execute_tool(description, *args):
        """Execute a checking tool with its arguments."""
        command_line = list(args) + files_and_directories
        click.echo('{}: {}'.format(description, ' '.join(command_line)))
        rv = call(command_line)
        if rv != 0:
            exit(rv)

    if fix_imports:
        execute_tool('Fixing import order', 'isort', '-rc')
    execute_tool('Checking code style', 'flake8')


@click.command()
def clean():
    """Remove *.pyc and *.pyo files recursively starting at current directory.

    Borrowed from Flask-Script, converted to use Click.
    """
    for dirpath, _, filenames in os.walk('.'):
        for filename in filenames:
            if filename.endswith('.pyc') or filename.endswith('.pyo'):
                full_pathname = os.path.join(dirpath, filename)
                click.echo('Removing {}'.format(full_pathname))
                os.remove(full_pathname)


@click.command()
@click.option('--url', default=None,
              help='Url to test (ex. /static/image.png)')
@click.option('--order', default='rule',
              help='Property on Rule to order by (default: rule)')
@with_appcontext
def urls(url, order):
    """Display all of the url matching routes for the project.

    Borrowed from Flask-Script, converted to use Click.
    """
    rows = []
    column_headers = ('Rule', 'Endpoint', 'Arguments')

    if url:
        try:
            rule, arguments = (
                current_app.url_map.bind('localhost')
                .match(url, return_rule=True))
            rows.append((rule.rule, rule.endpoint, arguments))
            column_length = 3
        except (NotFound, MethodNotAllowed) as e:
            rows.append(('<{}>'.format(e), None, None))
            column_length = 1
    else:
        rules = sorted(
            current_app.url_map.iter_rules(),
            key=lambda rule: getattr(rule, order))
        for rule in rules:
            rows.append((rule.rule, rule.endpoint, None))
        column_length = 2

    str_template = ''
    table_width = 0

    if column_length >= 1:
        max_rule_length = max(len(r[0]) for r in rows)
        max_rule_length = max_rule_length if max_rule_length > 4 else 4
        str_template += '{:' + str(max_rule_length) + '}'
        table_width += max_rule_length

    if column_length >= 2:
        max_endpoint_length = max(len(str(r[1])) for r in rows)
        max_endpoint_length = (
            max_endpoint_length if max_endpoint_length > 8 else 8)
        str_template += '  {:' + str(max_endpoint_length) + '}'
        table_width += 2 + max_endpoint_length

    if column_length >= 3:
        max_arguments_length = max(len(str(r[2])) for r in rows)
        max_arguments_length = (
            max_arguments_length if max_arguments_length > 9 else 9)
        str_template += '  {:' + str(max_arguments_length) + '}'
        table_width += 2 + max_arguments_length

    click.echo(str_template.format(*column_headers[:column_length]))
    click.echo('-' * table_width)

    for row in rows:
        click.echo(str_template.format(*row[:column_length]))
