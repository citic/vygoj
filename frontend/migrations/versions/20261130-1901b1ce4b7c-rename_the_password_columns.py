""" rename the password columns to password_hash

The columns keep the hashes of the passwords of users and of the self-enrollment of sections, never
the passwords, so their names end in _hash, as the names of the other hashes. Renamed columns keep
their values.

Revision ID: 1901b1ce4b7c
Revises: 81d707478812
Create Date: 2026-11-30 22:17:40.374103 """
from alembic import op

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '1901b1ce4b7c'
down_revision = '81d707478812'
branch_labels = None
depends_on = None

# Tables whose password column is renamed
TABLES = ('users', 'course_sections')

def upgrade():
    """ Change the schema of the previous revision to this one """
    for table in TABLES:
        op.alter_column(table, 'password', new_column_name='password_hash')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    for table in TABLES:
        op.alter_column(table, 'password_hash', new_column_name='password')
