""" let the study plans tell who enrolls

Revision ID: 4d8a1c6e92f7
Revises: 2c7a94e1b6f5
Create Date: 2026-12-31 08:40:12.604173 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '4d8a1c6e92f7'
down_revision = '2c7a94e1b6f5'
branch_labels = None
depends_on = None

# The tables that tell whether their sections are of the free courses
TABLES = ('course_sections', 'teaching_teams')
# The columns that a course has one team of each kind of sections for
TEAM_KEY = ['course_id', 'year', 'term']

def replace_level_index(old_levels: str, new_levels: str):
    """ An academic unit has a degree at most of each of the new levels, instead of the old ones """
    op.drop_index('degrees_unit_level_key', table_name='degrees',
        postgresql_where=sa.text(f'level IN ({old_levels})'))
    op.create_index('degrees_unit_level_key', 'degrees', ['unit_id', 'level'], unique=True,
        postgresql_where=sa.text(f'level IN ({new_levels})'))

def upgrade():
    """ Change the schema of the previous revision to this one: the sections and teams have a kind,
    regular, complementary, or free, instead of whether they are free, and the regular sections of
    the offers have neither self-enrollment nor password, since the study plans of the students
    tell who enrolls in them. The students who are enrolled stay """
    op.drop_constraint('course_sections_free_check', 'course_sections', type_='check')
    op.drop_constraint('teaching_teams_term_key', 'teaching_teams', type_='unique')
    for table in TABLES:
        op.add_column(table, sa.Column('kind', sa.String(length=16), server_default='regular',
            nullable=False))
        op.execute(f"UPDATE {table} SET kind = 'free' WHERE is_free")
        op.drop_column(table, 'is_free')
    op.create_unique_constraint('teaching_teams_term_key', 'teaching_teams', [*TEAM_KEY, 'kind'])
    op.execute("UPDATE course_sections SET self_enroll = false, password = NULL"
        " WHERE offer_id IS NOT NULL AND kind = 'regular'")
    op.create_check_constraint('course_sections_kind_check', 'course_sections',
        "kind = 'regular' OR offer_id IS NOT NULL")
    op.create_check_constraint('course_sections_enrollment_check', 'course_sections',
        "offer_id IS NULL OR kind <> 'regular' OR (NOT self_enroll AND password IS NULL)")
    replace_level_index("'service', 'free'", "'service', 'complementary', 'free'")

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one, without
    complementary courses: their degrees become bachelor's degrees, their sections are as the ones
    of the careers, and their teams are deleted if there is another one of the course in the term,
    and their schemes stay without owner. The students enroll by themselves in every section of the
    offers, whose passwords are lost """
    replace_level_index("'service', 'complementary', 'free'", "'service', 'free'")
    op.execute("UPDATE degrees SET level = 'bachelor' WHERE level = 'complementary'")
    op.drop_constraint('course_sections_enrollment_check', 'course_sections', type_='check')
    op.drop_constraint('course_sections_kind_check', 'course_sections', type_='check')
    op.execute("UPDATE course_sections SET self_enroll = true"
        " WHERE offer_id IS NOT NULL AND kind = 'regular'")
    op.drop_constraint('teaching_teams_term_key', 'teaching_teams', type_='unique')
    op.execute("DELETE FROM teaching_teams AS complementary USING teaching_teams AS others WHERE"
        " complementary.kind = 'complementary' AND others.kind = 'regular'"
        " AND others.course_id = complementary.course_id AND others.year = complementary.year"
        " AND others.term = complementary.term")
    for table in TABLES:
        op.add_column(table, sa.Column('is_free', sa.Boolean(), server_default='false',
            nullable=False))
        op.execute(f"UPDATE {table} SET is_free = true WHERE kind = 'free'")
        op.drop_column(table, 'kind')
    op.create_unique_constraint('teaching_teams_term_key', 'teaching_teams',
        [*TEAM_KEY, 'is_free'])
    op.create_check_constraint('course_sections_free_check', 'course_sections',
        'NOT is_free OR offer_id IS NOT NULL')
