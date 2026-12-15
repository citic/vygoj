""" add the section code of the progress and the runs

The grades of students are kept in their section, by its code, as their answers and the branches of
their student repos, so a student who repeats a course in another section starts again (#95). The
grades stored before get the code of the section where the user is enrolled in their course, unless
they own the course and see it as its professor, or else 0000x00000, the code of the users who run
a course without enrollment. A user has one grade per material of each section, which a unique key
keeps: of the grades that would repeat, the last one stored is kept.

A run in another section is not answered with the result of the last run of the problem in the old
section, so it is graded and saved in its own section. The runs stored before, which are kept for a
day, get 0000x00000.

Revision ID: 034b668c9279
Revises: 3e8a51c0d2f7
Create Date: 2026-12-14 23:09:10.348871 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '034b668c9279'
down_revision = '3e8a51c0d2f7'
branch_labels = None
depends_on = None

# Code of the section of the users who run a course without enrollment (NO_SECTION_CODE)
NO_SECTION_CODE = '0000x00000'

# The code of the section where the user of each grade is enrolled in its course, as section_code()
# of src/courses/course_section.py makes it, e.g. 2026b11002, unless they own the course, which is
# not hidden: its professor sees the main branch, without section
ENROLLED_SECTION_CODE = sa.text("""
    UPDATE progress SET section_code = (
        SELECT lpad(sections.year::text, 4, '0')
            || CASE sections.term WHEN 'I' THEN 'a' WHEN 'II' THEN 'b' WHEN 'III' THEN 'c'
                ELSE 'x' END
            || lpad(sections.campus_code::text, 2, '0') || lpad(sections.number::text, 3, '0')
        FROM enrollments
        JOIN course_sections AS sections ON sections.id = enrollments.section_id
        JOIN repo_courses AS courses ON courses.id = enrollments.course_id
        JOIN professor_repos AS repos ON repos.id = courses.repo_id
        WHERE enrollments.user_id = progress.user_id AND courses.name = progress.course
            AND (courses.hidden OR repos.user_id <> progress.user_id))
""")

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('progress', sa.Column('section_code', sa.String(length=10), nullable=True))
    op.execute(ENROLLED_SECTION_CODE)
    op.execute(sa.text('UPDATE progress SET section_code = :code WHERE section_code IS NULL')
        .bindparams(code=NO_SECTION_CODE))
    op.execute('DELETE FROM progress WHERE user_id IS NULL')
    op.execute("""
        DELETE FROM progress USING progress AS later
        WHERE later.user_id = progress.user_id AND later.course = progress.course
            AND later.section_code = progress.section_code
            AND later.evaluation = progress.evaluation AND later.id > progress.id
    """)
    op.alter_column('progress', 'section_code', existing_type=sa.String(length=10),
        nullable=False)
    op.alter_column('progress', 'user_id', existing_type=sa.INTEGER(), nullable=False)
    op.create_unique_constraint('progress_evaluation_key', 'progress',
        ['user_id', 'course', 'section_code', 'evaluation'])
    op.add_column('runs', sa.Column('section_code', sa.String(length=10), nullable=False,
        server_default=NO_SECTION_CODE))
    op.alter_column('runs', 'section_code', existing_type=sa.String(length=10),
        server_default=None)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. A user had
    one grade per material of a course, the last one stored of its sections """
    op.drop_column('runs', 'section_code')
    op.drop_constraint('progress_evaluation_key', 'progress', type_='unique')
    op.execute("""
        DELETE FROM progress USING progress AS later
        WHERE later.user_id = progress.user_id AND later.course = progress.course
            AND later.evaluation = progress.evaluation AND later.id > progress.id
    """)
    op.alter_column('progress', 'user_id', existing_type=sa.INTEGER(), nullable=True)
    op.drop_column('progress', 'section_code')
