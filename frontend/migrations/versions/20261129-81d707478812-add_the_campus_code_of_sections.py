""" add the campus code of sections

The code of a section (e.g. 2026b11002) names the folders of the solutions of its students, so
two sections of a course never share its parts: the year, term, campus code, and number. The
names of the institution and campus leave the unique constraint. The downgrade fails if two
sections of a course differ only in their campus code.

Revision ID: 81d707478812
Revises: 2afe8af4a70c
Create Date: 2026-11-29 23:43:45.192981 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '81d707478812'
down_revision = '2afe8af4a70c'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('course_sections', sa.Column('campus_code', sa.Integer(), server_default='0',
        nullable=False))
    op.drop_constraint('course_sections_number_key', 'course_sections', type_='unique')
    op.create_unique_constraint('course_sections_number_key', 'course_sections',
        ['course_id', 'year', 'term', 'campus_code', 'number'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_constraint('course_sections_number_key', 'course_sections', type_='unique')
    op.create_unique_constraint('course_sections_number_key', 'course_sections',
        ['course_id', 'year', 'term', 'institution', 'campus', 'number'])
    op.drop_column('course_sections', 'campus_code')
