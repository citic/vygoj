""" let the offers of free courses have no term

Revision ID: e52b8d3f7a14
Revises: 7c40e9b2f8d1
Create Date: 2026-12-29 17:02:18.390772 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'e52b8d3f7a14'
down_revision = '7c40e9b2f8d1'
branch_labels = None
depends_on = None

# The columns that a course has one team for, before this revision
TEAM_KEY = ['course_id', 'year', 'term']

def upgrade():
    """ Change the schema of the previous revision to this one: the sections and teams of the free
    courses are apart from the other ones, and their offers may have neither year nor term. No
    stored offer is of free courses, since the previous revision added their degrees """
    for table in ('course_sections', 'teaching_teams'):
        op.add_column(table, sa.Column('is_free', sa.Boolean(), server_default='false',
            nullable=False))
    op.execute("UPDATE course_sections SET is_free = true FROM plan_offers AS offers, study_plans"
        " AS plans, degrees WHERE offers.id = course_sections.offer_id AND plans.id ="
        " offers.plan_id AND degrees.id = plans.degree_id AND degrees.level = 'free'")
    op.create_check_constraint('course_sections_free_check', 'course_sections',
        'NOT is_free OR offer_id IS NOT NULL')
    op.create_check_constraint('plan_offers_year_check', 'plan_offers', "year > 0 OR term = ''")
    op.drop_constraint('teaching_teams_term_key', 'teaching_teams', type_='unique')
    op.create_unique_constraint('teaching_teams_term_key', 'teaching_teams',
        [*TEAM_KEY, 'is_free'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one, where a course
    has one team in a term: the one of its free sections is deleted if there is another one, and
    its schemes stay without owner """
    op.drop_constraint('teaching_teams_term_key', 'teaching_teams', type_='unique')
    op.execute('DELETE FROM teaching_teams AS free USING teaching_teams AS others WHERE'
        ' free.is_free AND NOT others.is_free AND others.course_id = free.course_id'
        ' AND others.year = free.year AND others.term = free.term')
    op.create_unique_constraint('teaching_teams_term_key', 'teaching_teams', TEAM_KEY)
    op.drop_constraint('plan_offers_year_check', 'plan_offers', type_='check')
    op.drop_constraint('course_sections_free_check', 'course_sections', type_='check')
    for table in ('teaching_teams', 'course_sections'):
        op.drop_column(table, 'is_free')
