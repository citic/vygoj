""" add the permission of coordinators to see grades

Revision ID: b81f4d6c0e93
Revises: e4b7d29a6c15
Create Date: 2026-12-31 19:20:41.530274 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'b81f4d6c0e93'
down_revision = 'e4b7d29a6c15'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. No institution enables the
    permission, and no coordinator has it, until somebody gives it """
    op.add_column('academic_units', sa.Column('coordinators_see_grades', sa.Boolean(),
        server_default=sa.false(), nullable=False))
    op.create_check_constraint('academic_units_coordinators_see_grades_check', 'academic_units',
        'parent_id IS NULL OR NOT coordinators_see_grades')
    op.add_column('teaching_teams', sa.Column('sees_grades', sa.Boolean(),
        server_default=sa.false(), nullable=False))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('teaching_teams', 'sees_grades')
    op.drop_constraint('academic_units_coordinators_see_grades_check', 'academic_units',
        type_='check')
    op.drop_column('academic_units', 'coordinators_see_grades')
