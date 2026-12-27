""" add the degrees of the academic units, and their study plans

Revision ID: 8f1d4c6ab270
Revises: 5c2e8d1a9f46
Create Date: 2026-12-26 20:41:17.302846 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '8f1d4c6ab270'
down_revision = '5c2e8d1a9f46'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('degrees',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('unit_id', sa.Integer(), nullable=False),
        sa.Column('institution_id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=16), nullable=False),
        sa.Column('level', sa.String(length=16), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.CheckConstraint("code <> ''", name='degrees_code_check'),
        sa.CheckConstraint("title <> ''", name='degrees_title_check'),
        sa.ForeignKeyConstraint(['unit_id'], ['academic_units.id'],
            name=op.f('degrees_unit_id_fkey')),
        sa.ForeignKeyConstraint(['institution_id'], ['academic_units.id'],
            name=op.f('degrees_institution_id_fkey')),
        sa.PrimaryKeyConstraint('id', name=op.f('degrees_pkey')))
    op.create_index(op.f('degrees_unit_id_idx'), 'degrees', ['unit_id'])
    op.create_index('degrees_code_key', 'degrees',
        ['institution_id', sa.text('lower(code)')], unique=True)
    op.create_table('study_plans',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('degree_id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=16), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('start_year', sa.Integer(), nullable=True),
        sa.Column('start_term', sa.String(length=3), nullable=False),
        sa.CheckConstraint("code <> ''", name='study_plans_code_check'),
        sa.CheckConstraint("start_year IS NOT NULL OR start_term = ''",
            name='study_plans_start_term_check'),
        sa.ForeignKeyConstraint(['degree_id'], ['degrees.id'],
            name=op.f('study_plans_degree_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('study_plans_pkey')))
    op.create_index('study_plans_code_key', 'study_plans',
        ['degree_id', sa.text('lower(code)')], unique=True)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index('study_plans_code_key', table_name='study_plans')
    op.drop_table('study_plans')
    op.drop_index('degrees_code_key', table_name='degrees')
    op.drop_index(op.f('degrees_unit_id_idx'), table_name='degrees')
    op.drop_table('degrees')
