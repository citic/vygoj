""" add the extensions of the students

The professor of a section extends the deadlines of a student (#234): the dates of the student in
each material, over the ones of the section, as the table section_deadlines has the ones by hand of
the section.

Revision ID: d1b25abeae4b
Revises: e2b7490fa6d1
Create Date: 2026-12-23 21:12:53.294429 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'd1b25abeae4b'
down_revision = 'e2b7490fa6d1'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('student_deadlines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('material', sa.String(length=255), nullable=False),
        sa.Column('start', sa.DateTime(timezone=True)),
        sa.Column('deadline', sa.DateTime(timezone=True)),
        sa.CheckConstraint('start IS NOT NULL OR deadline IS NOT NULL',
            name='student_deadlines_dates_check'),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('student_deadlines_section_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('student_deadlines_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('student_deadlines_pkey')),
        sa.UniqueConstraint('section_id', 'user_id', 'material',
            name=op.f('student_deadlines_section_id_user_id_material_key')))
    op.create_index(op.f('student_deadlines_user_id_idx'), 'student_deadlines', ['user_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The students
    lose their extensions """
    op.drop_table('student_deadlines')
