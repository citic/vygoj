""" let sections break down components of their team

Revision ID: d90c5b27ae41
Revises: c6a17e93d4f2
Create Date: 2026-12-31 22:31:08.271940 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'd90c5b27ae41'
down_revision = 'c6a17e93d4f2'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. All the components stay as the
    team has them """
    op.add_column('assessment_components', sa.Column('in_team', sa.Boolean(),
        server_default=sa.true(), nullable=False))
    op.create_table('section_breakdowns',
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('component_id', sa.Integer(), nullable=False),
        sa.Column('scheme_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name='section_breakdowns_section_id_fkey', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['component_id'], ['assessment_components.id'],
            name='section_breakdowns_component_id_fkey', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['scheme_id'], ['assessment_schemes.id'],
            name='section_breakdowns_scheme_id_fkey'),
        sa.PrimaryKeyConstraint('section_id', 'component_id', name='section_breakdowns_pkey'))
    op.create_index('section_breakdowns_component_id_idx', 'section_breakdowns',
        ['component_id'])
    op.create_index('section_breakdowns_scheme_id_idx', 'section_breakdowns', ['scheme_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The sections
    with their own breakdowns take the ones of the team, without the grades of their tasks """
    op.drop_table('section_breakdowns')
    op.drop_column('assessment_components', 'in_team')
