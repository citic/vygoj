""" add the sections of the offers

Revision ID: b84c5e19d3f6
Revises: f30b7d95a2ce
Create Date: 2026-12-28 15:22:08.417330 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'b84c5e19d3f6'
down_revision = 'f30b7d95a2ce'
branch_labels = None
depends_on = None

# The columns that a section has only when a professor opens it
COURSE_COLUMNS = (('course_id', sa.Integer()), ('commit', sa.String(length=64)),
    ('assessment_scheme_id', sa.Integer()))
CHECKS = {
    'course_sections_course_check': '(course_id IS NULL) = (commit IS NULL)'
        ' AND (course_id IS NULL) = (assessment_scheme_id IS NULL)',
    'course_sections_offer_check': '(offer_id IS NULL) = (offered_course_id IS NULL)',
    'course_sections_origin_check': 'course_id IS NOT NULL OR offer_id IS NOT NULL',
}

def upgrade():
    """ Change the schema of the previous revision to this one """
    for name, kind in COURSE_COLUMNS:
        op.alter_column('course_sections', name, existing_type=kind, nullable=True)
    op.add_column('course_sections', sa.Column('offer_id', sa.Integer(), nullable=True))
    op.add_column('course_sections', sa.Column('offered_course_id', sa.Integer(), nullable=True))
    op.add_column('course_sections',
        sa.Column('virtuality', sa.String(length=16), server_default='', nullable=False))
    op.add_column('course_sections',
        sa.Column('room', sa.String(length=100), server_default='', nullable=False))
    op.create_index(op.f('course_sections_offer_id_idx'), 'course_sections', ['offer_id'])
    op.create_foreign_key(op.f('course_sections_offer_id_fkey'), 'course_sections', 'plan_offers',
        ['offer_id'], ['id'])
    op.create_foreign_key(op.f('course_sections_offered_course_id_fkey'), 'course_sections',
        'institution_courses', ['offered_course_id'], ['id'])
    op.create_unique_constraint('course_sections_offered_number_key', 'course_sections',
        ['offered_course_id', 'year', 'term', 'campus_code', 'number'])
    for name, condition in CHECKS.items():
        op.create_check_constraint(name, 'course_sections', condition)
    op.create_table('section_lessons',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('day', sa.Integer(), nullable=False),
        sa.Column('start_time', sa.Time(), nullable=False),
        sa.Column('end_time', sa.Time(), nullable=False),
        sa.CheckConstraint('day BETWEEN 1 AND 7', name='section_lessons_day_check'),
        sa.CheckConstraint('start_time < end_time', name='section_lessons_time_check'),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('section_lessons_section_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('section_lessons_pkey')))
    op.create_index(op.f('section_lessons_section_id_idx'), 'section_lessons', ['section_id'])
    op.create_table('section_professors',
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('section_professors_section_id_fkey'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('section_professors_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('section_id', 'user_id', name=op.f('section_professors_pkey')))
    op.create_index(op.f('section_professors_user_id_idx'), 'section_professors', ['user_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one, which cannot
    have the sections that no professor opened """
    op.drop_table('section_professors')
    op.drop_table('section_lessons')
    op.execute('DELETE FROM course_sections WHERE course_id IS NULL')
    for name in CHECKS:
        op.drop_constraint(name, 'course_sections', type_='check')
    op.drop_constraint('course_sections_offered_number_key', 'course_sections', type_='unique')
    op.drop_index(op.f('course_sections_offer_id_idx'), 'course_sections')
    for name in ('room', 'virtuality', 'offered_course_id', 'offer_id'):
        op.drop_column('course_sections', name)
    for name, kind in COURSE_COLUMNS:
        op.alter_column('course_sections', name, existing_type=kind, nullable=False)
