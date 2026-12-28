""" add the professors of every section

Revision ID: 5d92b7e4c1a6
Revises: c3e81f6a47d2
Create Date: 2026-12-28 20:15:08.417263 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '5d92b7e4c1a6'
down_revision = 'c3e81f6a47d2'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one: the professors of a section are its
    rows, instead of the owner of the repo of its course, who gets a row in the sections without
    them, the ones that no unit offers. The copies that the assistants keep of a section have room
    for the names of all its professors """
    op.execute(sa.text("""INSERT INTO section_professors (section_id, user_id, position)
        SELECT course_sections.id, professor_repos.user_id, 0 FROM course_sections
        JOIN repo_courses ON repo_courses.id = course_sections.course_id
        JOIN professor_repos ON professor_repos.id = repo_courses.repo_id
        WHERE NOT EXISTS (SELECT 1 FROM section_professors
            WHERE section_professors.section_id = course_sections.id)"""))
    op.alter_column('section_assistants', 'professor_name', new_column_name='professor_names',
        existing_type=sa.String(length=128), type_=sa.String(length=650), existing_nullable=False)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one, where only the
    sections of the offers have professors. The other professors of the sections lose them, and the
    names that do not fit are cut """
    op.alter_column('section_assistants', 'professor_names', new_column_name='professor_name',
        existing_type=sa.String(length=650), type_=sa.String(length=128), existing_nullable=False,
        postgresql_using='left(professor_names, 128)')
    op.execute(sa.text("""DELETE FROM section_professors USING course_sections
        WHERE course_sections.id = section_professors.section_id
            AND course_sections.offer_id IS NULL"""))
