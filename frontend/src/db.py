""" Database common objects and functions """
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData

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
