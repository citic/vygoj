""" add the assessments of concepts

The assessments of the concepts of the students of each section by its professor (#228): a row per
assessment of a concept, with the level of each dimension (0 to 3, or none) and the notes for the
student and for the professor.

Revision ID: 555adfa0d94a
Revises: d7a2482ed01a
Create Date: 2026-12-19 21:05:58.585098 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '555adfa0d94a'
down_revision = 'd7a2482ed01a'
branch_labels = None
depends_on = None

# Dimensions of the assessment of a concept, each with the level of the help of the student
DIMENSIONS = ('explains', 'applies', 'transfers')
# Index of the assessments of each concept of a student, in the order of their dates
STUDENT_INDEX = 'concept_assessments_user_id_course_section_code_concept_code_created_idx'

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('concept_assessments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('course', sa.String(length=64), nullable=False),
        sa.Column('section_code', sa.String(length=10), nullable=False),
        sa.Column('concept_code', sa.String(length=64), nullable=False),
        sa.Column('created', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated', sa.DateTime(timezone=True), nullable=False),
        *(sa.Column(dimension, sa.SmallInteger(), nullable=True) for dimension in DIMENSIONS),
        sa.Column('student_notes', sa.String(length=4000), nullable=False),
        sa.Column('professor_notes', sa.String(length=4000), nullable=False),
        *(sa.CheckConstraint(f'{dimension} BETWEEN 0 AND 3',
            name=f'concept_assessments_{dimension}_check') for dimension in DIMENSIONS),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('concept_assessments_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('concept_assessments_pkey')))
    op.create_index(op.f('concept_assessments_course_section_code_idx'), 'concept_assessments',
        ['course', 'section_code'], unique=False)
    op.create_index(op.f(STUDENT_INDEX), 'concept_assessments',
        ['user_id', 'course', 'section_code', 'concept_code', 'created'], unique=False)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f(STUDENT_INDEX), table_name='concept_assessments')
    op.drop_index(op.f('concept_assessments_course_section_code_idx'),
        table_name='concept_assessments')
    op.drop_table('concept_assessments')
