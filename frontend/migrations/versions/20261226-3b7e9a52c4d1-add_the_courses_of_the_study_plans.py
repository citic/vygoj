""" add the courses of the study plans, and the ones of the institutions, which the plans share

Revision ID: 3b7e9a52c4d1
Revises: 8f1d4c6ab270
Create Date: 2026-12-26 22:14:05.418273 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '3b7e9a52c4d1'
down_revision = '8f1d4c6ab270'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('institution_courses',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('institution_id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=16), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.CheckConstraint("code <> ''", name='institution_courses_code_check'),
        sa.CheckConstraint("name <> ''", name='institution_courses_name_check'),
        sa.ForeignKeyConstraint(['institution_id'], ['academic_units.id'],
            name=op.f('institution_courses_institution_id_fkey')),
        sa.PrimaryKeyConstraint('id', name=op.f('institution_courses_pkey')))
    op.create_index('institution_courses_code_key', 'institution_courses',
        ['institution_id', sa.text('lower(code)')], unique=True)
    op.create_table('plan_courses',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plan_id', sa.Integer(), nullable=False),
        sa.Column('course_id', sa.Integer(), nullable=True),
        sa.Column('slot_code', sa.String(length=16), nullable=False),
        sa.Column('slot_name', sa.String(length=200), nullable=False),
        sa.Column('credits', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('term', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.CheckConstraint("(course_id IS NULL) = (slot_code <> '')",
            name='plan_courses_slot_code_check'),
        sa.CheckConstraint("(slot_code <> '') = (slot_name <> '')",
            name='plan_courses_slot_name_check'),
        sa.CheckConstraint('credits >= 0', name='plan_courses_credits_check'),
        sa.CheckConstraint('term > 0', name='plan_courses_term_check'),
        sa.ForeignKeyConstraint(['plan_id'], ['study_plans.id'],
            name=op.f('plan_courses_plan_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['course_id'], ['institution_courses.id'],
            name=op.f('plan_courses_course_id_fkey')),
        sa.PrimaryKeyConstraint('id', name=op.f('plan_courses_pkey')),
        sa.UniqueConstraint('plan_id', 'course_id',
            name=op.f('plan_courses_plan_id_course_id_key')))
    op.create_index(op.f('plan_courses_course_id_idx'), 'plan_courses', ['course_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f('plan_courses_course_id_idx'), table_name='plan_courses')
    op.drop_table('plan_courses')
    op.drop_index('institution_courses_code_key', table_name='institution_courses')
    op.drop_table('institution_courses')
