""" add the starts by hand of the sections

When the professor of a section shifts the deadlines that follow one (#235), the materials that have
not opened open those days later or earlier too, so a material may have a start by hand, with a
deadline by hand or without it.

Revision ID: e2b7490fa6d1
Revises: c7d05b83e916
Create Date: 2026-12-23 19:42:18.317460 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'e2b7490fa6d1'
down_revision = 'c7d05b83e916'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('section_deadlines', sa.Column('start', sa.DateTime(timezone=True)))
    op.alter_column('section_deadlines', 'deadline', nullable=True)
    op.create_check_constraint('section_deadlines_dates_check', 'section_deadlines',
        'start IS NOT NULL OR deadline IS NOT NULL')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The materials
    with only a start by hand open again when the catalog says """
    op.drop_constraint('section_deadlines_dates_check', 'section_deadlines', type_='check')
    op.execute('DELETE FROM section_deadlines WHERE deadline IS NULL')
    op.alter_column('section_deadlines', 'deadline', nullable=False)
    op.drop_column('section_deadlines', 'start')
