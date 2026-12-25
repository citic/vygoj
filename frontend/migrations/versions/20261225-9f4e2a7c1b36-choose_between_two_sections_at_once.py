""" choose between two sections at once

A student may take an indefinite section of a course and the one of a term at once (#244), and
chooses which one they see. The enrollment keeps when they last entered its section, null if they
never chose it.

Revision ID: 9f4e2a7c1b36
Revises: b3e85f1c02d7
Create Date: 2026-12-25 10:12:41.370518 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '9f4e2a7c1b36'
down_revision = 'b3e85f1c02d7'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('enrollments', sa.Column('entered_at', sa.DateTime(timezone=True),
        nullable=True))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('enrollments', 'entered_at')
