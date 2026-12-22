""" assess concepts with rubrics

The concepts are assessed with a rubric, as the tasks (#229): the one of VygOJ, a rubric and a scale
without course that this migration stores, with the dimensions and the levels that the
assessments had, or the one that the component of the concepts of a scheme chooses. The schemes
whose weights of the dimensions or points of the levels were not the defaults get a rubric of
their own, without name, with the points as the values of its levels. The assessments keep a value
for each criterion, instead of a level for each dimension, which gives the same achievement.

Revision ID: b7c4d19e02fa
Revises: 41375f6f8d4b
Create Date: 2026-12-21 18:04:11.218407 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'b7c4d19e02fa'
down_revision = '41375f6f8d4b'
branch_labels = None
depends_on = None

# The rubric and the scale of VygOJ, in English: the pages show them in the language of the user
# (BUILTIN_TEXTS of src/courses/rubric.py)
RUBRIC = { 'name': 'Dynamic assessment',
    'description': 'Dynamic assessment of a concept in an interview' }
SCALE = { 'name': 'Mediation', 'description': 'The help that the student needed' }
CRITERIA = (('Explains', 'Explains the concept in their own words'),
    ('Applies', 'Applies the concept to solve a problem'),
    ('Transfers', 'Transfers the concept to a new situation'))
LEVELS = ('Does not achieve it yet', 'Achieves it with much help', 'Achieves it with little help',
    'Achieves it without help')
DIMENSIONS = ('explains', 'applies', 'transfers')
DEFAULT_WEIGHTS = (30, 40, 30)
DEFAULT_POINTS = (0, 1, 2, 3)
# The code of a section, as section_code() of src/courses/course_section.py
SECTION_CODE = ("lpad(sections.year::text, 4, '0') || CASE sections.term WHEN 'I' THEN 'a'"
    " WHEN 'II' THEN 'b' WHEN 'III' THEN 'c' ELSE 'x' END || lpad(sections.campus_code::text, 2,"
    " '0') || lpad(sections.number::text, 3, '0')")
# The assessments of the sections, which join them by the name of their course and their code
SECTION_ASSESSMENTS = (' FROM course_sections AS sections JOIN repo_courses AS courses ON'
    ' courses.id = sections.course_id WHERE assessments.course = courses.name AND'
    f' assessments.section_code = {SECTION_CODE}')

def execute(statement: str, **values):
    """ Run a statement with its values, and return its result """
    return op.get_bind().execute(sa.text(statement), values)

def scale_levels(points) -> list:
    """ Return the levels of a scale, [(name, value)], from the points of the levels: the values of
    a scale go up, so of the levels with the same points only the lowest one stays, and a scale
    has at least two levels """
    levels = {}
    for name, value in zip(LEVELS, points):
        levels.setdefault(value, name)
    if len(levels) == 1:
        levels = { 0: LEVELS[0], max(*levels, 1): LEVELS[-1] }
    return [(name, value) for value, name in sorted(levels.items())]

def add_rubric(weights, points, scale: dict, rubric: dict, **owner) -> int:
    """ Store a rubric with the criteria of the dimensions, of the given weights, and its scale,
    with levels of the given points, and the given names and descriptions, of the given course
    and section. Return the id of the rubric """
    owner = { 'course_id': None, 'section_id': None, 'name': None, 'description': '', **owner }
    scale_id = execute("INSERT INTO scales (course_id, owner_section_id, name, description, kind)"
        " VALUES (:course_id, :section_id, :name, :description, 'discrete') RETURNING id",
        **{ **owner, **scale }).scalar()
    for position, (name, value) in enumerate(scale_levels(points)):
        execute('INSERT INTO scale_levels (scale_id, position, name, value) VALUES (:scale_id,'
            ' :position, :name, :value)', scale_id=scale_id, position=position, name=name,
            value=value)
    rubric_id = execute('INSERT INTO rubrics (course_id, owner_section_id, name, description)'
        ' VALUES (:course_id, :section_id, :name, :description) RETURNING id',
        **{ **owner, **rubric }).scalar()
    for position, ((name, description), weight) in enumerate(zip(CRITERIA, weights)):
        execute('INSERT INTO rubric_criteria (rubric_id, position, name, description, weight,'
            ' scale_id) VALUES (:rubric_id, :position, :name, :description, :weight, :scale_id)',
            rubric_id=rubric_id, position=position, name=name, description=description,
            weight=weight, scale_id=scale_id)
    return rubric_id

def move_schemes() -> None:
    """ Give a rubric of its own to each scheme whose weights or points are not the defaults, and
    their points as values to the assessments of the sections that use it """
    schemes = execute('SELECT id, course_id, owner_section_id, level_points, explains_weight,'
        ' applies_weight, transfers_weight FROM assessment_schemes WHERE NOT nested').all()
    for scheme_id, course_id, section_id, points, *weights in schemes:
        if (tuple(points), tuple(weights)) == (DEFAULT_POINTS, DEFAULT_WEIGHTS):
            continue
        rubric_id = add_rubric(weights, points, {}, {}, course_id=course_id,
            section_id=section_id)
        execute("UPDATE assessment_components SET rubric_id = :rubric_id WHERE scheme_id ="
            " :scheme_id AND kind = 'concepts'", rubric_id=rubric_id, scheme_id=scheme_id)
        # The arrays of PostgreSQL start at 1
        values = ', '.join(f'(CAST(:points AS float[]))[assessments.{dimension} + 1]'
            for dimension in DIMENSIONS)
        execute(f'UPDATE concept_assessments AS assessments SET criterion_values = ARRAY[{values}]'
            f'{SECTION_ASSESSMENTS} AND sections.assessment_scheme_id = :scheme_id AND'
            ' num_nonnulls(explains, applies, transfers) > 0', points=list(points),
            scheme_id=scheme_id)

def upgrade():
    """ Change the schema of the previous revision to this one """
    for table in ('rubrics', 'scales'):
        op.alter_column(table, 'course_id', existing_type=sa.Integer(), nullable=True)
    add_rubric(DEFAULT_WEIGHTS, DEFAULT_POINTS, SCALE, RUBRIC)
    op.drop_constraint('assessment_components_rubric_check', 'assessment_components',
        type_='check')
    op.create_check_constraint('assessment_components_rubric_check', 'assessment_components',
        "rubric_id IS NULL OR kind IN ('tasks', 'concepts')")
    op.add_column('concept_assessments', sa.Column('criterion_values', sa.ARRAY(sa.Float()),
        nullable=True))
    move_schemes()
    execute('UPDATE concept_assessments SET criterion_values = ARRAY[explains, applies,'
        ' transfers]::float[] WHERE criterion_values IS NULL AND num_nonnulls(explains, applies,'
        ' transfers) > 0')
    op.create_check_constraint('concept_assessments_criterion_values_check',
        'concept_assessments', 'cardinality(criterion_values) BETWEEN 1 AND 10 AND'
        ' 0 <= ALL (criterion_values) AND 100 >= ALL (criterion_values)')
    for dimension in DIMENSIONS:
        op.drop_column('concept_assessments', dimension)
        op.drop_column('assessment_schemes', f'{dimension}_weight')
    op.drop_column('assessment_schemes', 'level_points')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. Every scheme
    gets the default weights and points, the assessments with another rubric lose their values,
    and the tasks graded with the rubric or the scale of VygOJ keep only their scores """
    op.add_column('assessment_schemes', sa.Column('level_points', sa.ARRAY(sa.SmallInteger()),
        server_default='{0,1,2,3}', nullable=False))
    op.create_check_constraint('assessment_schemes_level_points_check', 'assessment_schemes',
        'cardinality(level_points) = 4 AND 0 <= ALL (level_points) AND 100 >= ALL (level_points)')
    for dimension, weight in zip(DIMENSIONS, DEFAULT_WEIGHTS):
        op.add_column('assessment_schemes', sa.Column(f'{dimension}_weight', sa.SmallInteger(),
            server_default=str(weight), nullable=False))
        op.create_check_constraint(f'assessment_schemes_{dimension}_weight_check',
            'assessment_schemes', f'{dimension}_weight BETWEEN 0 AND 100')
        op.add_column('concept_assessments', sa.Column(dimension, sa.SmallInteger(),
            nullable=True))
        op.create_check_constraint(f'concept_assessments_{dimension}_check',
            'concept_assessments', f'{dimension} BETWEEN 0 AND 3')
    execute('UPDATE concept_assessments AS assessments SET criterion_values = NULL'
        f'{SECTION_ASSESSMENTS} AND EXISTS (SELECT FROM assessment_components AS components WHERE'
        " components.scheme_id = sections.assessment_scheme_id AND components.kind = 'concepts'"
        ' AND components.rubric_id IS NOT NULL)')
    execute('UPDATE concept_assessments SET explains = criterion_values[1],'
        ' applies = criterion_values[2], transfers = criterion_values[3]')
    op.drop_column('concept_assessments', 'criterion_values')
    remove_builtin_items()
    op.drop_constraint('assessment_components_rubric_check', 'assessment_components',
        type_='check')
    op.create_check_constraint('assessment_components_rubric_check', 'assessment_components',
        "rubric_id IS NULL OR kind = 'tasks'")
    for table in ('rubrics', 'scales'):
        op.alter_column(table, 'course_id', existing_type=sa.Integer(), nullable=False)

def remove_builtin_items() -> None:
    """ Delete the rubric and the scale of VygOJ, and the rubrics with a criterion in that scale,
    after the components that use them take a direct grade, with the scores that they gave """
    builtin = ('(SELECT criteria.rubric_id FROM rubric_criteria AS criteria JOIN scales ON'
        ' scales.id = criteria.scale_id WHERE scales.course_id IS NULL)')
    execute('UPDATE task_grades SET criterion_values = NULL, scale_value = NULL WHERE component_id'
        f' IN (SELECT id FROM assessment_components WHERE rubric_id IN {builtin} OR scale_id IN'
        ' (SELECT id FROM scales WHERE course_id IS NULL))')
    execute("UPDATE assessment_components SET rubric_id = NULL WHERE kind = 'concepts' OR"
        f' rubric_id IN {builtin}')
    execute('UPDATE assessment_components SET scale_id = NULL WHERE scale_id IN (SELECT id FROM'
        ' scales WHERE course_id IS NULL)')
    execute(f'DELETE FROM rubrics WHERE id IN {builtin}')
    execute('DELETE FROM scales WHERE course_id IS NULL')
