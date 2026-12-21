""" add the grades of the assessment tasks

The grades of the tasks of the components of tasks of the assessment schemes (#229): a score from 0
to 100 for each task of each student of a section, with notes for the student, the professor who
changed it last, and when.

Revision ID: 77d069585f68
Revises: d9539c49e05d
Create Date: 2026-12-21 02:37:14.125731 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '77d069585f68'
down_revision = 'd9539c49e05d'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('task_grades',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('component_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('section_code', sa.String(length=10), nullable=False),
        sa.Column('task_number', sa.SmallInteger(), nullable=False),
        sa.Column('score', sa.Float(), nullable=True),
        sa.Column('student_notes', sa.String(length=4000), nullable=False),
        sa.Column('grader_id', sa.Integer(), nullable=True),
        sa.Column('updated', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('score BETWEEN 0 AND 100', name='task_grades_score_check'),
        sa.CheckConstraint('task_number BETWEEN 1 AND 100',
            name='task_grades_task_number_check'),
        sa.ForeignKeyConstraint(['component_id'], ['assessment_components.id'],
            name=op.f('task_grades_component_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['grader_id'], ['users.id'],
            name=op.f('task_grades_grader_id_fkey'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('task_grades_user_id_fkey'),
            ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('task_grades_pkey')),
        sa.UniqueConstraint('component_id', 'user_id', 'section_code', 'task_number',
            name=op.f('task_grades_component_id_user_id_section_code_task_number_key')))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('task_grades')
