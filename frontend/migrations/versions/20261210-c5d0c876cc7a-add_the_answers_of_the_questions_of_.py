""" add the answers of the questions of pages

Students answer the questions of the pages of courses: a row per variable of a question and
attempt, with its value and score, in the section of the student. The unique key keeps two
requests from storing the same attempt, and finds the answers of a user in a page.

Revision ID: c5d0c876cc7a
Revises: 8d32009cb4ac
Create Date: 2026-12-10 21:04:55.308559 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c5d0c876cc7a'
down_revision = '8d32009cb4ac'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('answers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('course', sa.String(length=64), nullable=False),
        sa.Column('section_code', sa.String(length=10), nullable=False),
        sa.Column('page', sa.String(length=64), nullable=False),
        sa.Column('question', sa.String(length=64), nullable=False),
        sa.Column('variable', sa.String(length=64), nullable=False),
        sa.Column('attempt', sa.Integer(), nullable=False),
        sa.Column('value', sa.String(length=256), nullable=False),
        sa.Column('score', sa.Float(), nullable=False),
        sa.Column('time', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('answers_user_id_fkey'),
            ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('answers_pkey')),
        sa.UniqueConstraint('user_id', 'course', 'section_code', 'page', 'question', 'variable',
            'attempt', name='answers_attempt_key'))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('answers')
