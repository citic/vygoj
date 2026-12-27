""" keep the students who withdrew

Revision ID: 5c2e8d1a9f46
Revises: 3d7f0b92c5ae
Create Date: 2026-12-26 17:20:31.482913 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '5c2e8d1a9f46'
down_revision = '3d7f0b92c5ae'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. Nobody stored who enrolled each
    student: in the sections with self-enrollment, the ones without data of the list of the
    professor count as enrolled by themselves, so they may withdraw """
    op.add_column('enrollments', sa.Column('self_enrolled', sa.Boolean(), nullable=False,
        server_default='false'))
    op.add_column('enrollments', sa.Column('withdrawn_at', sa.DateTime(timezone=True),
        nullable=True))
    op.add_column('enrollments', sa.Column('self_withdrawn', sa.Boolean(), nullable=False,
        server_default='false'))
    op.execute('UPDATE enrollments SET self_enrolled = true FROM course_sections'
        ' WHERE course_sections.id = enrollments.section_id AND course_sections.self_enroll'
        " AND enrollments.enrollment_type = '' AND enrollments.student_code = ''")

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one, which has no
    row for the students who withdrew """
    op.execute('DELETE FROM enrollments WHERE withdrawn_at IS NOT NULL')
    op.drop_column('enrollments', 'self_withdrawn')
    op.drop_column('enrollments', 'withdrawn_at')
    op.drop_column('enrollments', 'self_enrolled')
