""" add the grades of the students in their sections

Revision ID: 2c7a94e1b6f5
Revises: 9e3f5a71c0d8
Create Date: 2026-12-30 13:20:05.118342

The table starts empty. make grades stores the grades of the sections that exist, since they are
calculated with the repos of their courses """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '2c7a94e1b6f5'
down_revision = '9e3f5a71c0d8'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('course_grades',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('section_id', sa.Integer(), nullable=True),
        sa.Column('grade', sa.Float(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('course_name', sa.String(length=64), nullable=False),
        sa.Column('course_title', sa.String(length=256), nullable=False),
        sa.Column('section_code', sa.String(length=10), nullable=False),
        sa.Column('institution_id', sa.Integer(), nullable=True),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('term', sa.String(length=3), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=True),
        sa.CheckConstraint('grade BETWEEN 0 AND 100', name='course_grades_grade_check'),
        sa.ForeignKeyConstraint(['institution_id'], ['academic_units.id'],
            name=op.f('course_grades_institution_id_fkey'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('course_grades_section_id_fkey'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('course_grades_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('course_grades_pkey')),
        sa.UniqueConstraint('user_id', 'section_id',
            name=op.f('course_grades_user_id_section_id_key')))
    op.create_index(op.f('course_grades_section_id_idx'), 'course_grades', ['section_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f('course_grades_section_id_idx'), table_name='course_grades')
    op.drop_table('course_grades')
