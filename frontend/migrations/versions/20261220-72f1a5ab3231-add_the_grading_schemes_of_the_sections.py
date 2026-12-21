""" add the grading schemes of the sections

How the professor of each section grades its students (#228): a grading scheme per section, which
belongs to its course, with the points of the levels of the assessments of concepts, the weights of
their dimensions, and the minutes without changes that close an assessment, and its grading
components, a row each, with their kind and weight in the grade. The sections stored before get a
scheme each with the defaults that the pages used: levels of 0 to 3 points, dimensions of 30, 40,
and 30%, 120 minutes, and the components activities (40%) and concepts (60%).

Revision ID: 72f1a5ab3231
Revises: 555adfa0d94a
Create Date: 2026-12-20 02:19:19.438859 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '72f1a5ab3231'
down_revision = '555adfa0d94a'
branch_labels = None
depends_on = None

# Dimensions of the assessment of a concept, each with its weight in the scheme
DIMENSIONS = ('explains', 'applies', 'transfers')
# Components of the schemes of the sections stored before, with their positions and weights
DEFAULT_COMPONENTS = ((0, 'activities', 40), (1, 'concepts', 60))

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('grading_schemes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('course_id', sa.Integer(), nullable=False),
        sa.Column('level_points', sa.ARRAY(sa.SmallInteger()), server_default='{0,1,2,3}',
            nullable=False),
        sa.Column('explains_weight', sa.SmallInteger(), server_default='30', nullable=False),
        sa.Column('applies_weight', sa.SmallInteger(), server_default='40', nullable=False),
        sa.Column('transfers_weight', sa.SmallInteger(), server_default='30', nullable=False),
        sa.Column('lock_minutes', sa.SmallInteger(), server_default='120', nullable=False),
        sa.CheckConstraint('cardinality(level_points) = 4 AND 0 <= ALL (level_points)'
            ' AND 100 >= ALL (level_points)', name='grading_schemes_level_points_check'),
        *(sa.CheckConstraint(f'{dimension}_weight BETWEEN 0 AND 100',
            name=f'grading_schemes_{dimension}_weight_check') for dimension in DIMENSIONS),
        sa.CheckConstraint('lock_minutes BETWEEN 1 AND 1440',
            name='grading_schemes_lock_minutes_check'),
        sa.ForeignKeyConstraint(['course_id'], ['repo_courses.id'],
            name=op.f('grading_schemes_course_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('grading_schemes_pkey')))
    op.create_table('grading_components',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('scheme_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.SmallInteger(), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('weight', sa.SmallInteger(), nullable=False),
        sa.CheckConstraint('position BETWEEN 0 AND 9', name='grading_components_position_check'),
        sa.CheckConstraint('weight BETWEEN 0 AND 100', name='grading_components_weight_check'),
        sa.ForeignKeyConstraint(['scheme_id'], ['grading_schemes.id'],
            name=op.f('grading_components_scheme_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('grading_components_pkey')),
        sa.UniqueConstraint('scheme_id', 'position', deferrable=True, initially='DEFERRED',
            name='grading_components_position_key'))
    op.add_column('course_sections', sa.Column('grading_scheme_id', sa.Integer(), nullable=True))
    add_default_schemes()
    op.alter_column('course_sections', 'grading_scheme_id', existing_type=sa.Integer(),
        nullable=False)
    op.create_foreign_key(op.f('course_sections_grading_scheme_id_fkey'), 'course_sections',
        'grading_schemes', ['grading_scheme_id'], ['id'])

def add_default_schemes():
    """ Give each section stored before a scheme of its own with the defaults of the columns and
    DEFAULT_COMPONENTS """
    connection = op.get_bind()
    sections = connection.execute(sa.text('SELECT id, course_id FROM course_sections')).all()
    for section_id, course_id in sections:
        scheme_id = connection.execute(sa.text('INSERT INTO grading_schemes (course_id)'
            ' VALUES (:course_id) RETURNING id'), { 'course_id': course_id }).scalar_one()
        connection.execute(sa.text('INSERT INTO grading_components (scheme_id, position, kind,'
            ' weight) VALUES (:scheme_id, :position, :kind, :weight)'),
            [{ 'scheme_id': scheme_id, 'position': position, 'kind': kind, 'weight': weight }
                for position, kind, weight in DEFAULT_COMPONENTS])
        connection.execute(sa.text('UPDATE course_sections SET grading_scheme_id = :scheme_id'
            ' WHERE id = :section_id'), { 'scheme_id': scheme_id, 'section_id': section_id })

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_constraint(op.f('course_sections_grading_scheme_id_fkey'), 'course_sections',
        type_='foreignkey')
    op.drop_column('course_sections', 'grading_scheme_id')
    op.drop_table('grading_components')
    op.drop_table('grading_schemes')
