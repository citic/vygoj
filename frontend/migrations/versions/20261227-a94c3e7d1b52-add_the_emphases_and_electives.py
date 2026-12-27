""" add the emphases of the study plans, and their electives, which are courses without a term

Revision ID: a94c3e7d1b52
Revises: e7a2f90b6d38
Create Date: 2026-12-27 04:52:37.608214 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'a94c3e7d1b52'
down_revision = 'e7a2f90b6d38'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('plan_emphases',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plan_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.CheckConstraint("name <> ''", name='plan_emphases_name_check'),
        sa.ForeignKeyConstraint(['plan_id'], ['study_plans.id'],
            name=op.f('plan_emphases_plan_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('plan_emphases_pkey')))
    op.create_index('plan_emphases_name_key', 'plan_emphases',
        ['plan_id', sa.text('lower(name)')], unique=True)
    op.create_table('plan_course_emphases',
        sa.Column('plan_course_id', sa.Integer(), nullable=False),
        sa.Column('emphasis_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['plan_course_id'], ['plan_courses.id'],
            name=op.f('plan_course_emphases_plan_course_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['emphasis_id'], ['plan_emphases.id'],
            name=op.f('plan_course_emphases_emphasis_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('plan_course_id', 'emphasis_id',
            name=op.f('plan_course_emphases_pkey')))
    op.create_index(op.f('plan_course_emphases_emphasis_id_idx'), 'plan_course_emphases',
        ['emphasis_id'])
    # A course may be several times in a plan, in different emphases. The constraint was also the
    # index that finds the courses of a plan
    op.drop_constraint(op.f('plan_courses_plan_id_course_id_key'), 'plan_courses', type_='unique')
    op.create_index(op.f('plan_courses_plan_id_idx'), 'plan_courses', ['plan_id'])
    op.alter_column('plan_courses', 'term', existing_type=sa.Integer(), nullable=True)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The electives,
    and the courses that are again in a plan, are lost """
    op.execute('DELETE FROM plan_courses WHERE term IS NULL')
    op.execute('''DELETE FROM plan_courses AS again USING plan_courses AS first
        WHERE again.plan_id = first.plan_id AND again.course_id = first.course_id
            AND again.id > first.id''')
    op.alter_column('plan_courses', 'term', existing_type=sa.Integer(), nullable=False)
    op.drop_index(op.f('plan_courses_plan_id_idx'), table_name='plan_courses')
    op.create_unique_constraint(op.f('plan_courses_plan_id_course_id_key'), 'plan_courses',
        ['plan_id', 'course_id'])
    op.drop_index(op.f('plan_course_emphases_emphasis_id_idx'), table_name='plan_course_emphases')
    op.drop_table('plan_course_emphases')
    op.drop_index('plan_emphases_name_key', table_name='plan_emphases')
    op.drop_table('plan_emphases')
