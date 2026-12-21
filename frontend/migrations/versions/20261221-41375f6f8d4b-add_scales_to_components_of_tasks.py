""" add scales to components of tasks

A component of tasks may grade each task with a scale of levels, as a rubric of one criterion
(#229): the scale of the component, and the value of the scale in each grade of its tasks, from
which the server computes the score. Nothing before has them.

Revision ID: 41375f6f8d4b
Revises: e0858a1b0f32
Create Date: 2026-12-21 15:22:33.554235 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '41375f6f8d4b'
down_revision = 'e0858a1b0f32'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('assessment_components', sa.Column('scale_id', sa.Integer(), nullable=True))
    op.create_index('assessment_components_scale_id_idx', 'assessment_components', ['scale_id'])
    op.create_foreign_key('assessment_components_scale_id_fkey', 'assessment_components',
        'scales', ['scale_id'], ['id'])
    op.create_check_constraint('assessment_components_scale_check', 'assessment_components',
        "scale_id IS NULL OR kind = 'tasks' AND rubric_id IS NULL")
    op.add_column('task_grades', sa.Column('scale_value', sa.Float(), nullable=True))
    op.create_check_constraint('task_grades_scale_value_check', 'task_grades',
        'scale_value BETWEEN 0 AND 100')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The
    components with a scale take a direct grade, and keep their scores """
    op.drop_column('task_grades', 'scale_value')
    op.drop_column('assessment_components', 'scale_id')
