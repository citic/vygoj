""" count the daily activity of the users

Revision ID: b18e5f4a7c23
Revises: 70c9faede18a
Create Date: 2026-12-26 10:41:07.552318 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'b18e5f4a7c23'
down_revision = '70c9faede18a'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. The table starts empty: make
    activity fills it from the activity log """
    op.create_table('daily_activity',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('course', sa.String(length=64), nullable=False),
        sa.Column('section_code', sa.String(length=10), nullable=False),
        sa.Column('shared', sa.Boolean(), nullable=False),
        sa.Column('visits', sa.Integer(), nullable=False),
        sa.Column('runs', sa.Integer(), nullable=False),
        sa.Column('saves', sa.Integer(), nullable=False),
        sa.Column('answers', sa.Integer(), nullable=False),
        sa.Column('last_active', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('daily_activity_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'day', 'course', 'section_code', 'shared',
            name=op.f('daily_activity_pkey')))
    op.create_index('daily_activity_section_idx', 'daily_activity',
        ['course', 'section_code', 'day'], unique=False)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index('daily_activity_section_idx', table_name='daily_activity')
    op.drop_table('daily_activity')
