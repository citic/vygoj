""" turn the grading schemes into assessment schemes

The grading schemes of the sections become their assessment schemes (#229), since "grading scheme"
names the scale of the grades in other systems (e.g. Canvas): the tables, their constraints and
sequences, and the column of the sections are renamed. Their components get a description, and the
components that professors add, of assessment tasks, a name, a number of tasks, and how many of
them count, the best ones of each student. The components stored before are the ones of the
catalog (activities and concepts), which keep their rows.

Revision ID: d9539c49e05d
Revises: 72f1a5ab3231
Create Date: 2026-12-21 10:00:00.000000 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'd9539c49e05d'
down_revision = '72f1a5ab3231'
branch_labels = None
depends_on = None

# The renamed tables, before and after
TABLES = (('grading_schemes', 'assessment_schemes'), ('grading_components', 'assessment_components'))
# Constraints of each table, by its name before this revision, named after the table: the name of
# a constraint is the name of its table and its end
CONSTRAINTS = {
    'grading_schemes': ('pkey', 'course_id_fkey', 'level_points_check', 'explains_weight_check',
        'applies_weight_check', 'transfers_weight_check', 'lock_minutes_check'),
    'grading_components': ('pkey', 'scheme_id_fkey', 'position_key', 'position_check',
        'weight_check'),
}
# New checks of the components: the ones of the catalog are the first ones (activities, then
# concepts), and only the components of tasks have a name and a number of tasks, a component
# without tasks weighs nothing, and the best tasks that count are some of them
COMPONENT_CHECKS = {
    'kind_check': "kind = 'tasks' AND position >= 2 AND name IS NOT NULL AND task_count IS NOT"
        ' NULL OR name IS NULL AND task_count IS NULL AND counted IS NULL AND (kind ='
        " 'activities' AND position = 0 OR kind = 'concepts' AND position = 1)",
    'task_count_check': 'task_count BETWEEN 0 AND 100 AND (task_count > 0 OR weight = 0)',
    'counted_check': 'counted BETWEEN 1 AND task_count',
}

def upgrade():
    """ Change the schema of the previous revision to this one """
    rename_tables(TABLES)
    op.alter_column('course_sections', 'grading_scheme_id',
        new_column_name='assessment_scheme_id')
    op.execute('ALTER TABLE course_sections RENAME CONSTRAINT'
        ' course_sections_grading_scheme_id_fkey TO course_sections_assessment_scheme_id_fkey')
    op.add_column('assessment_components', sa.Column('description', sa.String(length=1000),
        server_default='', nullable=False))
    op.add_column('assessment_components', sa.Column('name', sa.String(length=60),
        nullable=True))
    op.add_column('assessment_components', sa.Column('task_count', sa.SmallInteger(),
        nullable=True))
    op.add_column('assessment_components', sa.Column('counted', sa.SmallInteger(),
        nullable=True))
    for name, condition in COMPONENT_CHECKS.items():
        op.create_check_constraint(f'assessment_components_{name}', 'assessment_components',
            condition)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one, dropping the
    components of tasks, which the previous one does not have """
    op.execute("DELETE FROM assessment_components WHERE kind = 'tasks'")
    for name in COMPONENT_CHECKS:
        op.drop_constraint(f'assessment_components_{name}', 'assessment_components',
            type_='check')
    for column in ('counted', 'task_count', 'name', 'description'):
        op.drop_column('assessment_components', column)
    op.execute('ALTER TABLE course_sections RENAME CONSTRAINT'
        ' course_sections_assessment_scheme_id_fkey TO course_sections_grading_scheme_id_fkey')
    op.alter_column('course_sections', 'assessment_scheme_id',
        new_column_name='grading_scheme_id')
    rename_tables([(new, old) for old, new in TABLES])

def rename_tables(pairs):
    """ Rename each table of the pairs (old, new), with its sequence and the constraints of
    CONSTRAINTS, which are named after it """
    for old, new in pairs:
        op.rename_table(old, new)
        op.execute(f'ALTER SEQUENCE {old}_id_seq RENAME TO {new}_id_seq')
        # CONSTRAINTS has the old names of the tables, which downgrade() gives as the new ones
        for end in CONSTRAINTS[old if old in CONSTRAINTS else new]:
            op.execute(f'ALTER TABLE {new} RENAME CONSTRAINT {old}_{end} TO {new}_{end}')
