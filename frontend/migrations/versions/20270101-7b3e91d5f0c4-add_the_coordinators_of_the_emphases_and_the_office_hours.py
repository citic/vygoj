""" add the coordinators of the emphases and the office hours

Revision ID: 7b3e91d5f0c4
Revises: 2f7ca04b8d63
Create Date: 2027-01-01 16:48:05.902713 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '7b3e91d5f0c4'
down_revision = '2f7ca04b8d63'
branch_labels = None
depends_on = None

# The tables with who coordinates a part of a study plan
COORDINATED = ('study_plans', 'plan_emphases')

def upgrade():
    """ Change the schema of the previous revision to this one """
    for table in COORDINATED:
        op.add_column(table, sa.Column('coordinator_id', sa.Integer(), nullable=True))
        op.create_index(op.f(f'{table}_coordinator_id_idx'), table, ['coordinator_id'])
        op.create_foreign_key(op.f(f'{table}_coordinator_id_fkey'), table, 'users',
            ['coordinator_id'], ['id'], ondelete='SET NULL')
    op.add_column('section_professors', sa.Column('office_place', sa.String(length=100),
        server_default='', nullable=False))
    op.create_table('office_hours',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('day', sa.Integer(), nullable=False),
        sa.Column('start_time', sa.Time(), nullable=False),
        sa.Column('end_time', sa.Time(), nullable=False),
        sa.CheckConstraint('day BETWEEN 1 AND 7', name=op.f('office_hours_day_check')),
        sa.CheckConstraint('start_time < end_time', name=op.f('office_hours_time_check')),
        sa.ForeignKeyConstraint(['section_id', 'user_id'],
            ['section_professors.section_id', 'section_professors.user_id'],
            name=op.f('office_hours_section_id_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('office_hours_pkey')))
    op.create_index('office_hours_section_id_user_id_idx', 'office_hours',
        ['section_id', 'user_id'])

def downgrade():
    """ Change the schema of this revision to the previous one """
    op.drop_table('office_hours')
    op.drop_column('section_professors', 'office_place')
    for table in COORDINATED:
        # The index and the foreign key go with the column
        op.drop_column(table, 'coordinator_id')
