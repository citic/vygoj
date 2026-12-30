""" add the students of the study plans

Revision ID: 9e3f5a71c0d8
Revises: b6d1f04c93e7
Create Date: 2026-12-30 09:12:47.305816 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '9e3f5a71c0d8'
down_revision = 'b6d1f04c93e7'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('institution_students',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('institution_id', sa.Integer(), nullable=False),
        sa.Column('student_code', sa.String(length=32), nullable=False),
        sa.Column('fullname', sa.String(length=128), nullable=False),
        sa.Column('email', sa.String(length=128), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.CheckConstraint("student_code <> ''", name='institution_students_student_code_check'),
        sa.CheckConstraint("email <> ''", name='institution_students_email_check'),
        sa.ForeignKeyConstraint(['institution_id'], ['academic_units.id'],
            name=op.f('institution_students_institution_id_fkey')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('institution_students_user_id_fkey'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('institution_students_pkey')),
        sa.UniqueConstraint('student_code', 'institution_id',
            name=op.f('institution_students_student_code_institution_id_key')),
        sa.UniqueConstraint('email', 'institution_id',
            name=op.f('institution_students_email_institution_id_key')),
        sa.UniqueConstraint('user_id', 'institution_id',
            name=op.f('institution_students_user_id_institution_id_key')))
    op.create_table('plan_students',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('plan_id', sa.Integer(), nullable=False),
        sa.Column('degree_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['student_id'], ['institution_students.id'],
            name=op.f('plan_students_student_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['plan_id'], ['study_plans.id'],
            name=op.f('plan_students_plan_id_fkey')),
        sa.ForeignKeyConstraint(['degree_id'], ['degrees.id'],
            name=op.f('plan_students_degree_id_fkey')),
        sa.PrimaryKeyConstraint('id', name=op.f('plan_students_pkey')),
        sa.UniqueConstraint('student_id', 'degree_id',
            name=op.f('plan_students_student_id_degree_id_key')))
    op.create_index(op.f('plan_students_plan_id_idx'), 'plan_students', ['plan_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f('plan_students_plan_id_idx'), table_name='plan_students')
    op.drop_table('plan_students')
    op.drop_table('institution_students')
