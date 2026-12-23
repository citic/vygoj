""" add the academic units

The institutions become a table, with the units inside them (faculties, schools, departments...) and
the user who heads each one, and sections are offered by a unit instead of having the name of their
institution as a text. Each name becomes an institution, without regard to case, and the sections
with it are offered by it. Only the heads of units are directors, so the role is taken from the
users who had it, and administrators give it back by choosing them as heads. The downgrade keeps
the name of the institution of each section, and the roles.

Revision ID: a4c91e7d2b58
Revises: ff25a93fc003
Create Date: 2026-12-23 12:50:12.418230 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'a4c91e7d2b58'
down_revision = 'ff25a93fc003'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('academic_units',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('parent_id', sa.Integer(), nullable=True),
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('acronym', sa.String(length=16), nullable=True),
        sa.Column('head_id', sa.Integer(), nullable=True),
        sa.CheckConstraint("name <> ''", name='academic_units_name_check'),
        sa.CheckConstraint('parent_id <> id', name='academic_units_parent_id_check'),
        sa.ForeignKeyConstraint(['head_id'], ['users.id'],
            name=op.f('academic_units_head_id_fkey'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['parent_id'], ['academic_units.id'],
            name=op.f('academic_units_parent_id_fkey')),
        sa.PrimaryKeyConstraint('id', name=op.f('academic_units_pkey')))
    op.create_index(op.f('academic_units_head_id_idx'), 'academic_units', ['head_id'])
    op.create_index(op.f('academic_units_parent_id_idx'), 'academic_units', ['parent_id'])
    op.create_index('academic_units_name_key', 'academic_units',
        [sa.literal_column('coalesce(parent_id, 0)'), sa.literal_column('lower(name)')],
        unique=True)
    op.add_column('course_sections', sa.Column('unit_id', sa.Integer(), nullable=True))
    op.create_index(op.f('course_sections_unit_id_idx'), 'course_sections', ['unit_id'])
    op.create_foreign_key(op.f('course_sections_unit_id_fkey'), 'course_sections',
        'academic_units', ['unit_id'], ['id'])
    op.execute("INSERT INTO academic_units (name) SELECT min(btrim(institution))"
        " FROM course_sections WHERE btrim(institution) <> '' GROUP BY lower(btrim(institution))"
        ' ORDER BY 1')
    op.execute('UPDATE course_sections SET unit_id = academic_units.id FROM academic_units'
        ' WHERE lower(btrim(course_sections.institution)) = lower(academic_units.name)')
    op.drop_column('course_sections', 'institution')
    # Users without roles are students
    op.execute("UPDATE users SET roles = CASE roles WHEN '{director}' THEN '{student}'"
        " ELSE array_remove(roles, 'director') END WHERE 'director' = ANY(roles)")

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.add_column('course_sections', sa.Column('institution', sa.String(length=128),
        server_default='', nullable=False))
    op.execute('WITH RECURSIVE tree AS (SELECT id, name FROM academic_units WHERE parent_id IS'
        ' NULL UNION ALL SELECT academic_units.id, tree.name FROM academic_units JOIN tree ON'
        ' academic_units.parent_id = tree.id) UPDATE course_sections SET institution = tree.name'
        ' FROM tree WHERE course_sections.unit_id = tree.id')
    op.alter_column('course_sections', 'institution', server_default=None)
    op.drop_constraint(op.f('course_sections_unit_id_fkey'), 'course_sections',
        type_='foreignkey')
    op.drop_index(op.f('course_sections_unit_id_idx'), 'course_sections')
    op.drop_column('course_sections', 'unit_id')
    op.drop_table('academic_units')
