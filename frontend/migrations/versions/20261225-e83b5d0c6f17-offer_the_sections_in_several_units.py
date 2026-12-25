""" offer the sections in several units: each section has an institution, and a list of units of it,
instead of only one unit, which was a unit or the institution itself

Revision ID: e83b5d0c6f17
Revises: c5a9e2b7084d
Create Date: 2026-12-25 15:12:36.418207 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'e83b5d0c6f17'
down_revision = 'c5a9e2b7084d'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('section_units',
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('unit_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('section_units_section_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['unit_id'], ['academic_units.id'],
            name=op.f('section_units_unit_id_fkey')),
        sa.PrimaryKeyConstraint('section_id', 'unit_id', name=op.f('section_units_pkey')))
    op.create_index(op.f('section_units_unit_id_idx'), 'section_units', ['unit_id'])
    op.add_column('course_sections', sa.Column('institution_id', sa.Integer(), nullable=True))
    op.create_foreign_key(op.f('course_sections_institution_id_fkey'), 'course_sections',
        'academic_units', ['institution_id'], ['id'])
    op.create_index(op.f('course_sections_institution_id_idx'), 'course_sections',
        ['institution_id'])
    # The institution of a section is the root of the tree of its unit
    op.execute('WITH RECURSIVE roots (id, institution_id) AS ('
        ' SELECT id, id FROM academic_units WHERE parent_id IS NULL'
        ' UNION ALL SELECT unit.id, roots.institution_id FROM academic_units AS unit'
        ' JOIN roots ON unit.parent_id = roots.id)'
        ' UPDATE course_sections SET institution_id = roots.institution_id FROM roots'
        ' WHERE roots.id = course_sections.unit_id')
    op.execute('INSERT INTO section_units (section_id, unit_id, position)'
        ' SELECT id, unit_id, 0 FROM course_sections WHERE unit_id <> institution_id')
    op.drop_index(op.f('course_sections_unit_id_idx'), table_name='course_sections')
    op.drop_constraint(op.f('course_sections_unit_id_fkey'), 'course_sections',
        type_='foreignkey')
    op.drop_column('course_sections', 'unit_id')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. A section keeps
    only its first unit """
    op.add_column('course_sections', sa.Column('unit_id', sa.Integer(), nullable=True))
    op.execute('UPDATE course_sections SET unit_id = coalesce((SELECT unit_id FROM section_units'
        ' WHERE section_id = course_sections.id ORDER BY position, unit_id LIMIT 1),'
        ' institution_id)')
    op.create_foreign_key(op.f('course_sections_unit_id_fkey'), 'course_sections',
        'academic_units', ['unit_id'], ['id'])
    op.create_index(op.f('course_sections_unit_id_idx'), 'course_sections', ['unit_id'])
    op.drop_index(op.f('course_sections_institution_id_idx'), table_name='course_sections')
    op.drop_constraint(op.f('course_sections_institution_id_fkey'), 'course_sections',
        type_='foreignkey')
    op.drop_column('course_sections', 'institution_id')
    op.drop_index(op.f('section_units_unit_id_idx'), table_name='section_units')
    op.drop_table('section_units')
