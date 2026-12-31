""" add the degrees that sections are reserved for

Revision ID: a93e5b07d2c4
Revises: 4d8a1c6e92f7
Create Date: 2026-12-31 08:52:37.219840 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'a93e5b07d2c4'
down_revision = '4d8a1c6e92f7'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. The table starts empty: no section
    is reserved """
    op.create_table('section_degrees',
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('degree_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['degree_id'], ['degrees.id'],
            name=op.f('section_degrees_degree_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('section_degrees_section_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('section_id', 'degree_id', name=op.f('section_degrees_pkey')))
    op.create_index(op.f('section_degrees_degree_id_idx'), 'section_degrees', ['degree_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f('section_degrees_degree_id_idx'), table_name='section_degrees')
    op.drop_table('section_degrees')
