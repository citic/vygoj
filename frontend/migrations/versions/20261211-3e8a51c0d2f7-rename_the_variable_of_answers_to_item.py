""" rename the variable column of the answers to item

What students answer in a question is an item, also in the pages and in the documents for
professors: a single choice, a field, or each item of a matrix. The renamed column keeps its values,
and the unique key of the attempts keeps its columns.

Revision ID: 3e8a51c0d2f7
Revises: c5d0c876cc7a
Create Date: 2026-12-11 10:00:00.000000 """
from alembic import op

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '3e8a51c0d2f7'
down_revision = 'c5d0c876cc7a'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.alter_column('answers', 'variable', new_column_name='item')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.alter_column('answers', 'item', new_column_name='variable')
