""" Database common objects and functions """
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData
from sqlalchemy.exc import IntegrityError

# Names of the constraints and indexes that the models do not name, the same that PostgreSQL gives
# them (e.g. users_username_key). Migrations refer to them by name to drop or change them, so the
# names must not depend on the database that created them
NAMING_CONVENTION = {
    'pk': '%(table_name)s_pkey',
    'fk': '%(table_name)s_%(column_0_N_name)s_fkey',
    'uq': '%(table_name)s_%(column_0_N_name)s_key',
    'ix': '%(table_name)s_%(column_0_N_name)s_idx',
}

# The database object maps Python objects to DB's tuples (ORM, object-relational mapping)
# This is a global object available to all sources. It is initialized in main.py
db = SQLAlchemy(metadata=MetaData(naming_convention=NAMING_CONVENTION))

# Largest id of the rows, the largest value of the integer columns of PostgreSQL
MAX_ID = 2**31 - 1

def is_id(value) -> bool:
    """ True if the value may be the id of a row. Ids come from URLs (<int:...>), which take
    integers of any size, and a query with one out of the range of the column fails, instead of
    finding nothing """
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MAX_ID

def commit_unique() -> bool:
    """ Commit the changes of the session. Return False, after a rollback, if another request
    stored the same row meanwhile, e.g. a double click, or deleted one that they refer to """
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return False
    return True

def execute_apart(statement):
    """ Run the statement (e.g. an UPDATE) in a transaction of its own, committed at once, so it
    never commits nor rolls back the changes of the session of the request, which may be half
    done. It must not change rows that the session changed or locked without a commit, or it
    would wait for them forever """
    with db.engine.begin() as connection:
        connection.execute(statement)
