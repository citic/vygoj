""" open materials earlier for a student

The professor of a section may open a material for one of its students before the others, e.g. an
exam before a trip. The mark tells those starts from the ones that moved later with their deadlines,
which never open before the section.

Revision ID: 2d7c6e90ab4f
Revises: 9f4e2a7c1b36
Create Date: 2026-12-25 12:25:08.514273 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '2d7c6e90ab4f'
down_revision = '9f4e2a7c1b36'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('student_deadlines', sa.Column('early', sa.Boolean(), nullable=False,
        server_default=sa.false()))
    op.create_check_constraint('student_deadlines_early_check', 'student_deadlines',
        'start IS NOT NULL OR NOT early')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. What opens
    earlier for a student opens as for the section again """
    op.execute('DELETE FROM student_deadlines WHERE early AND deadline IS NULL')
    op.execute('UPDATE student_deadlines SET start = NULL WHERE early')
    op.drop_constraint('student_deadlines_early_check', 'student_deadlines', type_='check')
    op.drop_column('student_deadlines', 'early')
