""" keep the history of the grades

Revision ID: 3d7f0b92c5ae
Revises: b18e5f4a7c23
Create Date: 2026-12-26 15:20:33.418207 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '3d7f0b92c5ae'
down_revision = 'b18e5f4a7c23'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. The table starts empty: nobody
    knows when the students got the grades that they already have """
    op.create_table('grade_history',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('course', sa.String(length=64), nullable=False),
        sa.Column('section_code', sa.String(length=10), nullable=False),
        sa.Column('evaluation', sa.String(length=64), nullable=True),
        sa.Column('component_id', sa.Integer(), nullable=True),
        sa.Column('task_number', sa.SmallInteger(), nullable=True),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('grade', sa.Float(), nullable=True),
        sa.CheckConstraint('num_nonnulls(evaluation, component_id) = 1 AND'
            ' num_nonnulls(component_id, task_number) <> 1', name='grade_history_item_check'),
        sa.CheckConstraint('grade BETWEEN 0 AND 100', name='grade_history_grade_check'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('grade_history_user_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['component_id'], ['assessment_components.id'],
            name=op.f('grade_history_component_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('grade_history_pkey')))
    op.create_index('grade_history_evaluation_key', 'grade_history',
        ['user_id', 'course', 'section_code', 'evaluation', 'day'], unique=True,
        postgresql_where=sa.text('evaluation IS NOT NULL'))
    op.create_index('grade_history_task_key', 'grade_history',
        ['component_id', 'user_id', 'course', 'section_code', 'task_number', 'day'], unique=True,
        postgresql_where=sa.text('component_id IS NOT NULL'))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index('grade_history_task_key', table_name='grade_history')
    op.drop_index('grade_history_evaluation_key', table_name='grade_history')
    op.drop_table('grade_history')
