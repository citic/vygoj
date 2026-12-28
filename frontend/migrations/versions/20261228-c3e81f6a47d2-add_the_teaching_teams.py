""" add the teaching teams

Revision ID: c3e81f6a47d2
Revises: b84c5e19d3f6
Create Date: 2026-12-28 17:40:31.205618 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c3e81f6a47d2'
down_revision = 'b84c5e19d3f6'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one: who coordinates the sections of each
    course of an institution in a term. Nobody does until the units name them """
    op.create_table('teaching_teams',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('course_id', sa.Integer(), nullable=False),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('term', sa.String(length=3), nullable=False),
        sa.Column('coordinator_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['course_id'], ['institution_courses.id'],
            name=op.f('teaching_teams_course_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['coordinator_id'], ['users.id'],
            name=op.f('teaching_teams_coordinator_id_fkey'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('teaching_teams_pkey')),
        sa.UniqueConstraint('course_id', 'year', 'term', name='teaching_teams_term_key'))
    op.create_index(op.f('teaching_teams_coordinator_id_idx'), 'teaching_teams',
        ['coordinator_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('teaching_teams')
