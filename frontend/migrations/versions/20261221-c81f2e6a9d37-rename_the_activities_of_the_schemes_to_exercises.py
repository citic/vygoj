""" rename the activities of the schemes to exercises

The component of the problems and pages of the catalog in the assessment schemes is of the kind
exercises instead of activities (#229), which are the assessment tasks of any component.

Revision ID: c81f2e6a9d37
Revises: b7c4d19e02fa
Create Date: 2026-12-21 20:31:40.612905 """
from alembic import op

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c81f2e6a9d37'
down_revision = 'b7c4d19e02fa'
branch_labels = None
depends_on = None

def rename_kind(old: str, new: str) -> None:
    """ Rename the kind of the component of the exercises, and allow only the new name """
    op.drop_constraint('assessment_components_kind_check', 'assessment_components', type_='check')
    op.execute(f"UPDATE assessment_components SET kind = '{new}' WHERE kind = '{old}'")
    op.create_check_constraint('assessment_components_kind_check', 'assessment_components',
        "kind = 'tasks' AND name IS NOT NULL AND task_count IS NOT NULL AND breakdown_id IS NULL"
        " OR kind = 'scheme' AND name IS NOT NULL AND task_count IS NULL AND counted IS NULL AND"
        ' breakdown_id IS NOT NULL OR name IS NULL AND task_count IS NULL AND counted IS NULL AND'
        f" breakdown_id IS NULL AND (kind = '{new}' AND position = 0 OR kind = 'concepts' AND"
        ' position = 1)')

def upgrade():
    """ Change the schema of the previous revision to this one """
    rename_kind('activities', 'exercises')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    rename_kind('exercises', 'activities')
