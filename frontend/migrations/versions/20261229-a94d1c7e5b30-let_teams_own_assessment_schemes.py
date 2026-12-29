""" let teams own assessment schemes

Revision ID: a94d1c7e5b30
Revises: 6e2a9d4c7b18
Create Date: 2026-12-29 10:12:44.381027 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'a94d1c7e5b30'
down_revision = '6e2a9d4c7b18'
branch_labels = None
depends_on = None

# The tables whose rows belong to a section, or to its team once somebody coordinates its course
ITEM_TABLES = ('assessment_schemes', 'rubrics', 'scales')

def upgrade():
    """ Change the schema of the previous revision to this one: the schemes, rubrics, and scales may
    belong to a teaching team. The stored ones stay in their sections until a coordinator applies
    them """
    for table in ITEM_TABLES:
        op.add_column(table, sa.Column('owner_team_id', sa.Integer(), nullable=True))
        op.create_index(op.f(f'{table}_owner_team_id_idx'), table, ['owner_team_id'])
        op.create_foreign_key(op.f(f'{table}_owner_team_id_fkey'), table, 'teaching_teams',
            ['owner_team_id'], ['id'], ondelete='SET NULL')
        op.create_check_constraint(f'{table}_owner_check', table,
            'owner_section_id IS NULL OR owner_team_id IS NULL')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The first
    section of each team takes its schemes, rubrics, and scales """
    for table in ITEM_TABLES:
        op.drop_constraint(f'{table}_owner_check', table, type_='check')
        op.execute(f'UPDATE {table} SET owner_section_id = (SELECT min(sections.id) FROM'
            ' course_sections AS sections JOIN teaching_teams AS teams ON teams.course_id ='
            ' sections.offered_course_id AND teams.year = sections.year AND teams.term ='
            f' sections.term WHERE teams.id = {table}.owner_team_id)'
            ' WHERE owner_team_id IS NOT NULL')
        op.drop_constraint(op.f(f'{table}_owner_team_id_fkey'), table, type_='foreignkey')
        op.drop_index(op.f(f'{table}_owner_team_id_idx'), table_name=table)
        op.drop_column(table, 'owner_team_id')
