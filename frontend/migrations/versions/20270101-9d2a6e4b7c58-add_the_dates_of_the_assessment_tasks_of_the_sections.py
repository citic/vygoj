""" add the dates of the assessment tasks of the sections

Revision ID: 9d2a6e4b7c58
Revises: 4c8f2d6a9e13
Create Date: 2027-01-01 22:45:09.160374 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '9d2a6e4b7c58'
down_revision = '4c8f2d6a9e13'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('task_dates',
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('component_id', sa.Integer(), nullable=False),
        sa.Column('task_number', sa.SmallInteger(), nullable=False),
        sa.Column('start', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deadline', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('start IS NOT NULL OR deadline IS NOT NULL',
            name='task_dates_dates_check'),
        sa.CheckConstraint('start < deadline', name='task_dates_order_check'),
        sa.CheckConstraint('task_number BETWEEN 1 AND 100', name='task_dates_task_number_check'),
        sa.ForeignKeyConstraint(['component_id'], ['assessment_components.id'],
            name=op.f('task_dates_component_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('task_dates_section_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('section_id', 'component_id', 'task_number',
            name=op.f('task_dates_pkey')))
    op.create_index(op.f('task_dates_component_id_idx'), 'task_dates', ['component_id'])

def downgrade():
    """ Change the schema of this revision to the previous one """
    op.drop_table('task_dates')
