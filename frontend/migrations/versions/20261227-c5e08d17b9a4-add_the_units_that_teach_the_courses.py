""" add the units that teach the courses of the study plans, and the prefixes of their codes

Revision ID: c5e08d17b9a4
Revises: 3b7e9a52c4d1
Create Date: 2026-12-27 00:12:41.530862 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c5e08d17b9a4'
down_revision = '3b7e9a52c4d1'
branch_labels = None
depends_on = None

# The unit that offers the degree of the plan of each course of a plan
PLAN_UNITS = """FROM study_plans JOIN degrees ON degrees.id = study_plans.degree_id
    WHERE study_plans.id = plan_courses.plan_id"""

def upgrade():
    """ Change the schema of the previous revision to this one. The unit of a course takes the place
    of its kind, which told only that another unit teaches it, not which one, so every course gets
    the unit of its plan (the first one that had it) """
    op.add_column('academic_units', sa.Column('course_prefixes', sa.ARRAY(sa.String(length=4)),
        server_default='{}', nullable=False))
    op.alter_column('academic_units', 'course_prefixes', server_default=None)
    op.add_column('institution_courses', sa.Column('unit_id', sa.Integer()))
    op.execute("""UPDATE institution_courses SET unit_id = (SELECT degrees.unit_id
        FROM plan_courses JOIN study_plans ON study_plans.id = plan_courses.plan_id
            JOIN degrees ON degrees.id = study_plans.degree_id
        WHERE plan_courses.course_id = institution_courses.id ORDER BY plan_courses.id LIMIT 1)""")
    # No plan has the others
    op.execute('DELETE FROM institution_courses WHERE unit_id IS NULL')
    op.alter_column('institution_courses', 'unit_id', nullable=False)
    op.create_foreign_key(op.f('institution_courses_unit_id_fkey'), 'institution_courses',
        'academic_units', ['unit_id'], ['id'])
    op.create_index(op.f('institution_courses_unit_id_idx'), 'institution_courses', ['unit_id'])
    op.add_column('plan_courses', sa.Column('slot_unit_id', sa.Integer()))
    op.execute(f"""UPDATE plan_courses SET slot_unit_id = degrees.unit_id {PLAN_UNITS}
        AND plan_courses.slot_code <> ''""")
    op.create_foreign_key(op.f('plan_courses_slot_unit_id_fkey'), 'plan_courses',
        'academic_units', ['slot_unit_id'], ['id'])
    op.create_index(op.f('plan_courses_slot_unit_id_idx'), 'plan_courses', ['slot_unit_id'])
    op.create_check_constraint('plan_courses_slot_unit_id_check', 'plan_courses',
        "(slot_code <> '') = (slot_unit_id IS NOT NULL)")
    op.drop_column('plan_courses', 'kind')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The courses of
    other units get the kind that told so """
    op.add_column('plan_courses', sa.Column('kind', sa.String(length=16), server_default='own',
        nullable=False))
    op.alter_column('plan_courses', 'kind', server_default=None)
    op.execute(f"""UPDATE plan_courses SET kind = 'service' {PLAN_UNITS}
        AND degrees.unit_id <> COALESCE(plan_courses.slot_unit_id, (SELECT unit_id
            FROM institution_courses WHERE institution_courses.id = plan_courses.course_id))""")
    op.drop_constraint('plan_courses_slot_unit_id_check', 'plan_courses', type_='check')
    op.drop_column('plan_courses', 'slot_unit_id')
    op.drop_column('institution_courses', 'unit_id')
    op.drop_column('academic_units', 'course_prefixes')
