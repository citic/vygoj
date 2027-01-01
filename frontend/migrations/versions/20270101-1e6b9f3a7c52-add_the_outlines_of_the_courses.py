""" add the outlines of the courses

Revision ID: 1e6b9f3a7c52
Revises: d90c5b27ae41
Create Date: 2027-01-01 10:12:44.318205 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '1e6b9f3a7c52'
down_revision = 'd90c5b27ae41'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('course_outlines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('course_id', sa.Integer(), nullable=False),
        sa.Column('content', sa.JSON(), nullable=False),
        sa.Column('start_year', sa.Integer(), nullable=True),
        sa.Column('start_term', sa.String(length=3), nullable=False),
        sa.Column('loaded_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("start_year IS NOT NULL OR start_term = ''",
            name=op.f('course_outlines_start_term_check')),
        sa.ForeignKeyConstraint(['course_id'], ['institution_courses.id'],
            name=op.f('course_outlines_course_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('course_outlines_pkey')),
        sa.UniqueConstraint('course_id', 'start_year', 'start_term',
            name=op.f('course_outlines_course_id_start_year_start_term_key')))
    op.create_index('course_outlines_draft_key', 'course_outlines', ['course_id'], unique=True,
        postgresql_where=sa.text('start_year IS NULL'))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('course_outlines')
