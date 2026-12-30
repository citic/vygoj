""" add the visits to units and the stars

Revision ID: 3f9c62e8a0d4
Revises: e52b8d3f7a14
Create Date: 2026-12-29 18:22:40.317905 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '3f9c62e8a0d4'
down_revision = 'e52b8d3f7a14'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. Both tables start empty """
    op.create_table('unit_visits',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('unit_id', sa.Integer(), nullable=False),
        sa.Column('weight', sa.Float(), nullable=False),
        sa.Column('last_day', sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(['unit_id'], ['academic_units.id'],
            name=op.f('unit_visits_unit_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('unit_visits_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'unit_id', name=op.f('unit_visits_pkey')))
    op.create_index(op.f('unit_visits_unit_id_idx'), 'unit_visits', ['unit_id'], unique=False)
    op.create_table('stars',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('course_name', sa.String(length=64), nullable=True),
        sa.Column('unit_id', sa.Integer(), nullable=True),
        sa.CheckConstraint('(course_name IS NULL) <> (unit_id IS NULL)',
            name=op.f('stars_item_check')),
        sa.ForeignKeyConstraint(['unit_id'], ['academic_units.id'],
            name=op.f('stars_unit_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('stars_user_id_fkey'),
            ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('stars_pkey')),
        sa.UniqueConstraint('user_id', 'course_name', name=op.f('stars_user_id_course_name_key')),
        sa.UniqueConstraint('user_id', 'unit_id', name=op.f('stars_user_id_unit_id_key')))
    op.create_index(op.f('stars_unit_id_idx'), 'stars', ['unit_id'], unique=False)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f('stars_unit_id_idx'), table_name='stars')
    op.drop_table('stars')
    op.drop_index(op.f('unit_visits_unit_id_idx'), table_name='unit_visits')
    op.drop_table('unit_visits')
