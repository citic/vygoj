""" let several repos have the same course

Revision ID: 8f1c6b3e9a52
Revises: 5d92b7e4c1a6
Create Date: 2026-12-28 22:40:31.905318 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '8f1c6b3e9a52'
down_revision = '5d92b7e4c1a6'
branch_labels = None
depends_on = None

CODE_FIELDS = ['year', 'term', 'campus_code', 'number']

def replace_section_constraints(key: str, check: str):
    """ Replace the constraint of the codes of the sections of a course, which it knows by the
    given column, and the check of the sections without course """
    op.drop_constraint('course_sections_number_key', 'course_sections', type_='unique')
    op.create_unique_constraint('course_sections_number_key', 'course_sections',
        [key, *CODE_FIELDS])
    op.drop_constraint('course_sections_course_check', 'course_sections', type_='check')
    op.create_check_constraint('course_sections_course_check', 'course_sections', check)

def upgrade():
    """ Change the schema of the previous revision to this one: a course name is unique only in its
    repo, and the sections have the name of their course, which with their code is unique in all the
    repos """
    op.drop_constraint('repo_courses_name_key', 'repo_courses', type_='unique')
    op.create_unique_constraint('repo_courses_repo_id_name_key', 'repo_courses',
        ['repo_id', 'name'])
    op.create_index('repo_courses_name_idx', 'repo_courses', ['name'])
    op.add_column('course_sections', sa.Column('course_name', sa.String(length=64)))
    op.execute(sa.text("""UPDATE course_sections SET course_name = repo_courses.name
        FROM repo_courses WHERE repo_courses.id = course_sections.course_id"""))
    replace_section_constraints('course_name', '(course_id IS NULL) = (commit IS NULL)'
        ' AND (course_id IS NULL) = (course_name IS NULL)'
        ' AND (course_id IS NULL) = (assessment_scheme_id IS NULL)')
    op.create_index('course_sections_course_id_idx', 'course_sections', ['course_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one, where a single
    repo has the course of a name: the first one with sections, or else the first one. It fails if
    the sections of a course show several repos, instead of deleting them """
    op.drop_index('course_sections_course_id_idx', 'course_sections')
    replace_section_constraints('course_id', '(course_id IS NULL) = (commit IS NULL)'
        ' AND (course_id IS NULL) = (assessment_scheme_id IS NULL)')
    op.drop_column('course_sections', 'course_name')
    op.execute(sa.text("""DELETE FROM repo_courses USING (
            SELECT id, row_number() OVER (PARTITION BY name ORDER BY id NOT IN (
                SELECT course_id FROM course_sections WHERE course_id IS NOT NULL), id) AS place
            FROM repo_courses) AS places
        WHERE places.id = repo_courses.id AND places.place > 1 AND NOT EXISTS (
            SELECT 1 FROM course_sections WHERE course_sections.course_id = repo_courses.id)"""))
    op.drop_index('repo_courses_name_idx', 'repo_courses')
    op.drop_constraint('repo_courses_repo_id_name_key', 'repo_courses', type_='unique')
    op.create_unique_constraint('repo_courses_name_key', 'repo_courses', ['name'])
