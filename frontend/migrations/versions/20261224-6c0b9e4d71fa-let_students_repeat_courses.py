""" let students repeat courses

A student may be enrolled in several sections of a course, one after the other (#93), so an
enrollment is unique by user and section, and the course, which only served to refuse a second
section of it, is left to the section. The periods of the sections, which must not overlap, are
checked by Enrollment.add() of src/courses/course_section.py.

Revision ID: 6c0b9e4d71fa
Revises: 59d2b7f41ce3
Create Date: 2026-12-24 22:06:16.482915 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '6c0b9e4d71fa'
down_revision = '59d2b7f41ce3'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.drop_constraint('enrollments_user_id_course_id_key', 'enrollments', type_='unique')
    op.drop_column('enrollments', 'course_id')
    op.create_unique_constraint(op.f('enrollments_user_id_section_id_key'), 'enrollments',
        ['user_id', 'section_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. A user had
    one section of a course: the last one where they enrolled is kept """
    op.drop_constraint(op.f('enrollments_user_id_section_id_key'), 'enrollments', type_='unique')
    op.add_column('enrollments', sa.Column('course_id', sa.Integer(), nullable=True))
    op.execute("""
        UPDATE enrollments SET course_id = course_sections.course_id
        FROM course_sections WHERE course_sections.id = enrollments.section_id
    """)
    op.execute("""
        DELETE FROM enrollments USING enrollments AS later
        WHERE later.user_id = enrollments.user_id AND later.course_id = enrollments.course_id
            AND later.id > enrollments.id
    """)
    op.alter_column('enrollments', 'course_id', existing_type=sa.Integer(), nullable=False)
    op.create_foreign_key(op.f('enrollments_course_id_fkey'), 'enrollments', 'repo_courses',
        ['course_id'], ['id'], ondelete='CASCADE')
    op.create_unique_constraint(op.f('enrollments_user_id_course_id_key'), 'enrollments',
        ['user_id', 'course_id'])
