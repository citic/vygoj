""" add named and nested assessment schemes

The assessment schemes get a name, unique without regard to case, so other sections use them, a
description, the section that owns them, the only one that changes them (the section of each
scheme, until now), and whether they are nested: the breakdown of a component of the new kind
scheme of another scheme (#229). A scheme may be used by sections of several courses, so the
grades of the tasks get the course of their section (the one of the scheme, until now).

Revision ID: afbf16da3306
Revises: 77d069585f68
Create Date: 2026-12-21 09:31:00.238696 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'afbf16da3306'
down_revision = '77d069585f68'
branch_labels = None
depends_on = None

# The kinds of the components: the catalog first, in the scheme of a section; the others have a
# name, and a number of tasks or a breakdown. Before, the catalog was first in every scheme, and
# only the components of tasks had a name
CATALOG_CHECK = ("name IS NULL AND task_count IS NULL AND counted IS NULL{breakdown} AND"
    " (kind = 'activities' AND position = 0 OR kind = 'concepts' AND position = 1)")
KIND_CHECK = ("kind = 'tasks' AND name IS NOT NULL AND task_count IS NOT NULL AND breakdown_id IS"
    " NULL OR kind = 'scheme' AND name IS NOT NULL AND task_count IS NULL AND counted IS NULL AND"
    ' breakdown_id IS NOT NULL OR ' + CATALOG_CHECK.format(breakdown=' AND breakdown_id IS NULL'))
OLD_KIND_CHECK = ("kind = 'tasks' AND position >= 2 AND name IS NOT NULL AND task_count IS NOT"
    ' NULL OR ' + CATALOG_CHECK.format(breakdown=''))

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('assessment_components', sa.Column('breakdown_id', sa.Integer(), nullable=True))
    op.create_index(op.f('assessment_components_breakdown_id_idx'), 'assessment_components',
        ['breakdown_id'], unique=False)
    op.create_foreign_key(op.f('assessment_components_breakdown_id_fkey'),
        'assessment_components', 'assessment_schemes', ['breakdown_id'], ['id'])
    op.drop_constraint('assessment_components_kind_check', 'assessment_components', type_='check')
    op.create_check_constraint('assessment_components_kind_check', 'assessment_components',
        KIND_CHECK)
    op.add_column('assessment_schemes', sa.Column('name', sa.String(length=60), nullable=True))
    op.create_check_constraint('assessment_schemes_name_check', 'assessment_schemes',
        "name <> ''")
    op.add_column('assessment_schemes', sa.Column('description', sa.String(length=1000),
        server_default='', nullable=False))
    op.add_column('assessment_schemes', sa.Column('nested', sa.Boolean(), server_default='false',
        nullable=False))
    op.add_column('assessment_schemes', sa.Column('owner_section_id', sa.Integer(),
        nullable=True))
    op.create_index('assessment_schemes_name_key', 'assessment_schemes',
        [sa.literal_column('lower(name)')], unique=True)
    op.create_foreign_key(op.f('assessment_schemes_owner_section_id_fkey'), 'assessment_schemes',
        'course_sections', ['owner_section_id'], ['id'], ondelete='SET NULL')
    # Each scheme had a section of its own, which owns it
    op.execute('UPDATE assessment_schemes SET owner_section_id = (SELECT min(course_sections.id)'
        ' FROM course_sections WHERE course_sections.assessment_scheme_id ='
        ' assessment_schemes.id)')
    # The grades take the course of the scheme of their component, the one of their section
    op.add_column('task_grades', sa.Column('course', sa.String(length=64), nullable=True))
    op.execute('UPDATE task_grades SET course = repo_courses.name FROM assessment_components'
        ' JOIN assessment_schemes ON assessment_schemes.id = assessment_components.scheme_id'
        ' JOIN repo_courses ON repo_courses.id = assessment_schemes.course_id'
        ' WHERE assessment_components.id = task_grades.component_id')
    op.alter_column('task_grades', 'course', nullable=False)
    op.drop_constraint(op.f('task_grades_component_id_user_id_section_code_task_number_key'),
        'task_grades', type_='unique')
    op.create_unique_constraint('task_grades_task_key', 'task_grades',
        ['component_id', 'user_id', 'course', 'section_code', 'task_number'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The
    components of schemes and the nested schemes are deleted, with the grades of their tasks, and
    the grades of a task in sections of the same code of other courses but the first one """
    op.execute("DELETE FROM assessment_components WHERE kind = 'scheme'")
    op.execute('DELETE FROM assessment_schemes WHERE nested')
    op.execute('DELETE FROM task_grades USING task_grades AS first'
        ' WHERE task_grades.id > first.id AND task_grades.component_id = first.component_id'
        ' AND task_grades.user_id = first.user_id'
        ' AND task_grades.section_code = first.section_code'
        ' AND task_grades.task_number = first.task_number')
    op.drop_constraint('task_grades_task_key', 'task_grades', type_='unique')
    op.create_unique_constraint(
        op.f('task_grades_component_id_user_id_section_code_task_number_key'), 'task_grades',
        ['component_id', 'user_id', 'section_code', 'task_number'])
    op.drop_column('task_grades', 'course')
    op.drop_constraint(op.f('assessment_schemes_owner_section_id_fkey'), 'assessment_schemes',
        type_='foreignkey')
    op.drop_index('assessment_schemes_name_key', table_name='assessment_schemes')
    op.drop_column('assessment_schemes', 'owner_section_id')
    op.drop_column('assessment_schemes', 'nested')
    op.drop_column('assessment_schemes', 'description')
    op.drop_constraint('assessment_schemes_name_check', 'assessment_schemes', type_='check')
    op.drop_column('assessment_schemes', 'name')
    op.drop_constraint('assessment_components_kind_check', 'assessment_components', type_='check')
    op.create_check_constraint('assessment_components_kind_check', 'assessment_components',
        OLD_KIND_CHECK)
    op.drop_constraint(op.f('assessment_components_breakdown_id_fkey'), 'assessment_components',
        type_='foreignkey')
    op.drop_index(op.f('assessment_components_breakdown_id_idx'),
        table_name='assessment_components')
    op.drop_column('assessment_components', 'breakdown_id')
