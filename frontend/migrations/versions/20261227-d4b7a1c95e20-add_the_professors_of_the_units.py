""" add the professors of the academic units

Revision ID: d4b7a1c95e20
Revises: a94c3e7d1b52
Create Date: 2026-12-27 14:20:36.518204 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'd4b7a1c95e20'
down_revision = 'a94c3e7d1b52'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('unit_professors',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('unit_id', sa.Integer(), nullable=False),
        sa.Column('institution_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('is_base', sa.Boolean(), nullable=False),
        sa.Column('appointment', sa.String(length=16), nullable=False),
        sa.Column('weekly_hours', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.CheckConstraint('weekly_hours >= 0', name='unit_professors_weekly_hours_check'),
        sa.ForeignKeyConstraint(['unit_id'], ['academic_units.id'],
            name=op.f('unit_professors_unit_id_fkey')),
        sa.ForeignKeyConstraint(['institution_id'], ['academic_units.id'],
            name=op.f('unit_professors_institution_id_fkey')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('unit_professors_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('unit_professors_pkey')),
        sa.UniqueConstraint('user_id', 'unit_id', name='unit_professors_user_id_key'))
    op.create_index(op.f('unit_professors_unit_id_idx'), 'unit_professors', ['unit_id'])
    op.create_index('unit_professors_base_key', 'unit_professors', ['user_id', 'institution_id'],
        unique=True, postgresql_where=sa.text('is_base'))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index('unit_professors_base_key', table_name='unit_professors',
        postgresql_where=sa.text('is_base'))
    op.drop_index(op.f('unit_professors_unit_id_idx'), table_name='unit_professors')
    op.drop_table('unit_professors')
