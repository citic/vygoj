""" add rubrics and scales of levels

The tasks of a component of tasks get a rubric, instead of a score each (#229): its criteria, with
their weights and the scales of their levels, discrete or continuous, whose levels have a name, a
value, and a descriptor. Rubrics and scales belong to the section that made them, as the
assessment schemes, and have an optional name, unique without regard to case. The grades of the
tasks keep the value of each criterion, and the score that they give.

Revision ID: e0858a1b0f32
Revises: 18f9453bfd3c
Create Date: 2026-12-21 10:59:35.063997 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'e0858a1b0f32'
down_revision = '18f9453bfd3c'
branch_labels = None
depends_on = None

def owned_table(name: str, *columns) -> None:
    """ Create the table of rubrics or of scales: its course, optional name, unique without regard
    to case, description, and section that owns it, and the given columns """
    op.create_table(name,
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('course_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=True),
        sa.Column('description', sa.String(length=1000), server_default='', nullable=False),
        *columns,
        sa.Column('owner_section_id', sa.Integer(), nullable=True),
        sa.CheckConstraint("name <> ''", name=f'{name}_name_check'),
        sa.ForeignKeyConstraint(['course_id'], ['repo_courses.id'],
            name=op.f(f'{name}_course_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_section_id'], ['course_sections.id'],
            name=op.f(f'{name}_owner_section_id_fkey'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f(f'{name}_pkey')))
    op.create_index(f'{name}_name_key', name, [sa.literal_column('lower(name)')], unique=True)
    op.create_index(op.f(f'{name}_owner_section_id_idx'), name, ['owner_section_id'],
        unique=False)

def row_table(name: str, parent: str, *columns, checks: tuple = ()) -> None:
    """ Create the table of the criteria of rubrics or of the levels of scales: the rows of the
    parent table, deleted with it, with their position, from 0 to 9, deferred so they may change
    their positions in a transaction, name, description, and the given columns and checks """
    parent_id = f'{parent[:-1]}_id'
    op.create_table(name,
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column(parent_id, sa.Integer(), nullable=False),
        sa.Column('position', sa.SmallInteger(), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('description', sa.String(length=1000), server_default='', nullable=False),
        *columns,
        sa.CheckConstraint("name <> ''", name=f'{name}_name_check'),
        sa.CheckConstraint('position BETWEEN 0 AND 9', name=f'{name}_position_check'),
        *checks,
        sa.ForeignKeyConstraint([parent_id], [f'{parent}.id'],
            name=op.f(f'{name}_{parent_id}_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f(f'{name}_pkey')),
        sa.UniqueConstraint(parent_id, 'position', deferrable=True, initially='DEFERRED',
            name=f'{name}_position_key'))

def upgrade():
    """ Change the schema of the previous revision to this one """
    owned_table('rubrics')
    owned_table('scales', sa.Column('kind', sa.String(length=16), nullable=False))
    op.create_check_constraint('scales_kind_check', 'scales',
        "kind IN ('discrete', 'continuous')")
    row_table('rubric_criteria', 'rubrics',
        sa.Column('weight', sa.SmallInteger(), nullable=False),
        sa.Column('scale_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['scale_id'], ['scales.id'],
            name=op.f('rubric_criteria_scale_id_fkey')),
        checks=(sa.CheckConstraint('weight BETWEEN 0 AND 100',
            name='rubric_criteria_weight_check'),))
    op.create_index(op.f('rubric_criteria_scale_id_idx'), 'rubric_criteria', ['scale_id'],
        unique=False)
    row_table('scale_levels', 'scales', sa.Column('value', sa.Float(), nullable=False),
        checks=(sa.CheckConstraint('value BETWEEN 0 AND 100', name='scale_levels_value_check'),))
    op.add_column('assessment_components', sa.Column('rubric_id', sa.Integer(), nullable=True))
    op.create_index(op.f('assessment_components_rubric_id_idx'), 'assessment_components',
        ['rubric_id'], unique=False)
    op.create_foreign_key(op.f('assessment_components_rubric_id_fkey'), 'assessment_components',
        'rubrics', ['rubric_id'], ['id'])
    op.create_check_constraint('assessment_components_rubric_check', 'assessment_components',
        "rubric_id IS NULL OR kind = 'tasks'")
    op.add_column('task_grades', sa.Column('criterion_values', sa.ARRAY(sa.Float()),
        nullable=True))
    op.create_check_constraint('task_grades_criterion_values_check', 'task_grades',
        'cardinality(criterion_values) BETWEEN 1 AND 10 AND 0 <= ALL (criterion_values)'
        ' AND 100 >= ALL (criterion_values)')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The tasks
    graded with a rubric keep their scores, without the values of their criteria """
    op.drop_constraint('task_grades_criterion_values_check', 'task_grades', type_='check')
    op.drop_column('task_grades', 'criterion_values')
    op.drop_constraint('assessment_components_rubric_check', 'assessment_components',
        type_='check')
    op.drop_constraint(op.f('assessment_components_rubric_id_fkey'), 'assessment_components',
        type_='foreignkey')
    op.drop_index(op.f('assessment_components_rubric_id_idx'), table_name='assessment_components')
    op.drop_column('assessment_components', 'rubric_id')
    op.drop_table('scale_levels')
    op.drop_index(op.f('rubric_criteria_scale_id_idx'), table_name='rubric_criteria')
    op.drop_table('rubric_criteria')
    for name in ('scales', 'rubrics'):
        op.drop_index(op.f(f'{name}_owner_section_id_idx'), table_name=name)
        op.drop_index(f'{name}_name_key', table_name=name)
        op.drop_table(name)
