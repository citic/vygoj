""" store the student codes of the sections

The code of a student in their institution, e.g. the carné of the University of Costa Rica, comes in
the class list of a section, and its signature sheets have it. A student has one in each
institution, so it is of their enrollment, or of their invitation until they log in.

Revision ID: 4a8c1e6fd290
Revises: e83b5d0c6f17
Create Date: 2026-12-25 18:20:41.302718 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '4a8c1e6fd290'
down_revision = 'e83b5d0c6f17'
branch_labels = None
depends_on = None

# The tables of the students of a section, enrolled and invited
TABLES = ('enrollments', 'section_invitations')

def upgrade():
    """ Change the schema of the previous revision to this one """
    for table in TABLES:
        op.add_column(table, sa.Column('student_code', sa.String(length=32), server_default='',
            nullable=False))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    for table in TABLES:
        op.drop_column(table, 'student_code')
