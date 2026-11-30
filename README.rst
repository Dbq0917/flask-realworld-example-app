.. image:: image.png

Quickstart
----------

CircleCI build:

.. image:: https://circleci.com/gh/gothinkster/flask-realworld-example-app.png


First, set your app's secret key as an environment variable. For example,
add the following to ``.bashrc`` or ``.bash_profile``.

.. code-block:: bash

    export CONDUIT_SECRET='something-really-secret'

Before running shell commands, set the ``FLASK_APP`` and ``FLASK_DEBUG``
environment variables ::

    export FLASK_APP=/path/to/autoapp.py
    export FLASK_DEBUG=1

Then run the following commands to bootstrap your environment ::

    git clone https://github.com/gothinkster/flask-realworld-example-app.git
    cd flask-realworld-example-app
    pip install -r requirements/dev.txt


Run the following commands to create your app's
database tables and perform the initial migration ::

    flask db init
    flask db migrate
    flask db upgrade

To run the web application use::

    flask run --with-threads


Deployment
----------

In your production environment, make sure the ``FLASK_DEBUG`` environment
variable is unset or is set to ``0``, so that ``ProdConfig`` is used, and
set ``DATABASE_URL`` which is your postgresql URI for example
``postgresql://localhost/example`` (this is set by default in heroku).

Token revocation
~~~~~~~~~~~~~~~~

Access tokens can be revoked before they expire in two ways:

* Changing a password bumps the user's ``token_version``, which invalidates
  every token previously issued to that user. The check reuses the user row
  already loaded on each authenticated request, so no extra database query is
  added. Tokens issued before this column existed have no version claim and
  keep working until they expire, so the upgrade does not force a global
  re-login.
* ``POST /api/user/logout`` blacklists only the presented token's ``jti``,
  leaving the user's other sessions untouched.

The blacklist is stored through Flask-Caching. Configure a shared cache
backend (for example ``CACHE_TYPE='redis'``) in production so revocations are
visible to every application process; blacklist entries expire on their own
when the corresponding token would have expired.

The new column requires a schema migration::

    flask db migrate
    flask db upgrade

Or, on an existing database without migrations::

    ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0;


Shell
-----

To open the interactive shell, run ::

    flask shell

By default, you will have access to the flask ``app`` and models.


Running Tests
-------------

To run all tests, run ::

    flask test


Migrations
----------

Whenever a database migration needs to be made. Run the following commands ::

    flask db migrate

This will generate a new migration script. Then run ::

    flask db upgrade

To apply the migration.

For a full migration command reference, run ``flask db --help``.
