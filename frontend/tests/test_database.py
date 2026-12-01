""" The database: the migrations of migrations/ build the schema of the models, both ways, with the
names of their constraints, and the data of users is deleted with them. The migrations run as make
database runs them, in their own process (flask db), on a second temporary database. See
"Database" and "Migrations" in design/readme.adoc """
import os
import subprocess
import sys

import pytest
import sqlalchemy

import conftest
from db import db

@pytest.fixture(name='empty_database')
def fixture_empty_database(test_database, tmp_path):
    """ Return a function that runs a command of flask db on a new empty database, and the engine
    of that database. The database is dropped after the test """
    name = f'{conftest.DATABASE_NAME}_m'
    uri = test_database.set(database=name)
    server = sqlalchemy.create_engine(conftest.SERVER_URI, isolation_level='AUTOCOMMIT')
    with server.connect() as connection:
        connection.execute(sqlalchemy.text(f'CREATE DATABASE "{name}"'))
    config = tmp_path / 'config.py'
    conftest.write_config(str(config), { **conftest.SETTINGS,
        'SQLALCHEMY_DATABASE_URI': uri.render_as_string(hide_password=False) })
    engine = sqlalchemy.create_engine(uri)
    def flask_db(*args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, '-m', 'flask', '--app', 'main', 'db', *args],
            cwd=conftest.SOURCE_FOLDER, capture_output=True, text=True,
            timeout=conftest.MIGRATION_TIMEOUT, check=False,
            env={ **os.environ, 'VYGOJ_CONFIG': str(config) })
    yield flask_db, engine
    engine.dispose()
    with server.connect() as connection:
        connection.execute(sqlalchemy.text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    server.dispose()

def tables(engine) -> set:
    """ Return the names of the tables of the database """
    return set(sqlalchemy.inspect(engine).get_table_names())

def test_migrations_both_ways(empty_database):
    """ The migrations make every table of the models, undo them down to an empty database, and
    make them again """
    flask_db, engine = empty_database
    models = { table.name for table in db.metadata.sorted_tables }
    process = flask_db('upgrade')
    assert process.returncode == 0, process.stderr
    assert tables(engine) == models | { 'alembic_version' }
    process = flask_db('downgrade', 'base')
    assert process.returncode == 0, process.stderr
    assert tables(engine) == { 'alembic_version' }
    process = flask_db('upgrade')
    assert process.returncode == 0, process.stderr
    assert tables(engine) == models | { 'alembic_version' }

def test_upgrade_of_an_updated_database(empty_database):
    """ A database that is up to date does not change """
    flask_db, _ = empty_database
    assert flask_db('upgrade').returncode == 0
    process = flask_db('upgrade')
    assert process.returncode == 0 and 'Running upgrade' not in process.stderr

def test_models_match_the_migrations(test_database):
    """ The models have no change that lacks its migration (make migration would write none) """
    assert test_database
    process = conftest.flask_db('check')
    assert process.returncode == 0, process.stdout + process.stderr

def test_one_head():
    """ Migrations form a line: two of them with the same parent would need a merge """
    process = conftest.flask_db('heads')
    assert process.returncode == 0, process.stderr
    assert len(process.stdout.strip().splitlines()) == 1, process.stdout

def test_names_of_constraints(test_database):
    """ Constraints have the names that PostgreSQL gives them, which migrations use """
    engine = sqlalchemy.create_engine(test_database)
    try:
        inspector = sqlalchemy.inspect(engine)
        unique = { constraint['name'] for table in ('users', 'course_sections', 'enrollments',
            'repo_courses', 'professor_repos', 'sso_providers', 'user_identities')
            for constraint in inspector.get_unique_constraints(table) }
        assert { 'users_username_key', 'users_email_key', 'course_sections_number_key',
            'repo_courses_name_key', 'sso_providers_alias_key' } <= unique
        assert inspector.get_pk_constraint('users')['name'] == 'users_pkey'
    finally:
        engine.dispose()

def test_data_of_users_is_deleted_with_them(test_database):
    """ Every foreign key to users deletes its rows with the user """
    engine = sqlalchemy.create_engine(test_database)
    try:
        inspector = sqlalchemy.inspect(engine)
        keys = [(table, key) for table in inspector.get_table_names()
            for key in inspector.get_foreign_keys(table) if key['referred_table'] == 'users']
        assert keys
        for table, key in keys:
            assert key['options'].get('ondelete') == 'CASCADE', (table, key['name'])
    finally:
        engine.dispose()
