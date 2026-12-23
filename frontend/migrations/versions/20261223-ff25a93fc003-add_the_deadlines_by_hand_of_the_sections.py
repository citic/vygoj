""" add the deadlines by hand of the sections

The professor of a section may set the deadline of each material of the contents of its course
(#214), instead of the one that the catalog of the course and the calendar of the section give it.

Revision ID: ff25a93fc003
Revises: c81f2e6a9d37
Create Date: 2026-12-23 00:30:32.911259 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'ff25a93fc003'
down_revision = 'c81f2e6a9d37'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('section_deadlines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('material', sa.String(length=255), nullable=False),
        sa.Column('deadline', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('section_deadlines_section_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('section_deadlines_pkey')),
        sa.UniqueConstraint('section_id', 'material',
            name=op.f('section_deadlines_section_id_material_key')))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('section_deadlines')
