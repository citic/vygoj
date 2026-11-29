""" Environment of the migrations of the database, run by Alembic through Flask-Migrate
(flask db upgrade, flask db migrate...) inside the context of the frontend app (src/main.py), which
gives the database and the models to compare with it """
import logging
from logging.config import fileConfig

from alembic import context
from flask import current_app
from sqlalchemy import text

# Any number that identifies the lock of the migrations among the advisory locks of PostgreSQL
MIGRATIONS_LOCK = 4040

config = context.config
fileConfig(config.config_file_name)
logger = logging.getLogger('alembic.env')

migrate = current_app.extensions['migrate']
# The URL goes to the configuration of Alembic with its password, escaped for the .ini syntax
config.set_main_option('sqlalchemy.url',
    migrate.db.engine.url.render_as_string(hide_password=False).replace('%', '%%'))

def skip_empty_revision(_context, _revision, directives):
    """ Do not write a migration when flask db migrate finds no changes in the models """
    if getattr(config.cmd_opts, 'autogenerate', False) and directives[0].upgrade_ops.is_empty():
        directives[:] = []
        logger.info('No changes in schema detected.')

def run_migrations_offline():
    """ Write the SQL of the migrations instead of running it (flask db upgrade --sql), to review
    it or to run it by hand """
    context.configure(url=config.get_main_option('sqlalchemy.url'),
        target_metadata=migrate.db.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online():
    """ Run the migrations in the database, in a single transaction: PostgreSQL changes the schema
    in transactions, so a failing migration leaves the database as it was """
    configure_args = dict(migrate.configure_args)
    configure_args.setdefault('process_revision_directives', skip_empty_revision)
    with migrate.db.engine.connect() as connection:
        context.configure(connection=connection, target_metadata=migrate.db.metadata,
            **configure_args)
        with context.begin_transaction():
            # Two servers started at the same time would run the same migrations in parallel. The
            # lock makes the second one wait, and then find the database updated
            connection.execute(text('SELECT pg_advisory_xact_lock(:key)'),
                {'key': MIGRATIONS_LOCK})
            context.run_migrations()

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
