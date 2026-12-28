""" let sections have no repo

Revision ID: 6e2a9d4c7b18
Revises: 8f1c6b3e9a52
Create Date: 2026-12-28 23:58:12.417650 """
import collections
import re
import unicodedata

from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '6e2a9d4c7b18'
down_revision = '8f1c6b3e9a52'
branch_labels = None
depends_on = None

# The tables whose rows belonged to the course of the section that made them
ITEM_TABLES = ('assessment_schemes', 'rubrics', 'scales')

def execute(statement: str, **values):
    """ Run the SQL statement with the given values, and return its result """
    return op.get_bind().execute(sa.text(statement), values)

def section_name(course_id: int, code: str) -> str:
    """ Return the name of a course of an institution in its sections, e.g. CI0112 for CI-0112, as
    InstitutionCourse.section_name() did """
    plain = unicodedata.normalize('NFKD', code)
    return re.sub('[^A-Za-z0-9]', '', plain).upper() or f'C{course_id}'

def name_sections():
    """ Name the sections without a course of a repo after their course in the institution, and stop
    if two sections would have the same name and code """
    names = { course_id: section_name(course_id, code) for course_id, code
        in execute('SELECT id, code FROM institution_courses') }
    # The unique key of the sections would stop the update without telling which ones
    keys = collections.Counter((name or names[course_id], *code) for name, course_id, *code
        in execute('SELECT course_name, offered_course_id, year, term, campus_code, number FROM'
            ' course_sections'))
    repeated = [' '.join(map(str, key)) for key, count in keys.items() if count > 1]
    if repeated:
        raise RuntimeError('These sections have the same course, year, term, campus code, and'
            f' number. Change the number of one of each: {"; ".join(repeated)}')
    for course_id, name in names.items():
        execute('UPDATE course_sections SET course_name = :name WHERE offered_course_id = :id AND'
            ' course_id IS NULL', name=name, id=course_id)

def add_schemes():
    """ Give an assessment scheme to each section without one, whose exercises and concepts weigh
    nothing """
    for (section_id,) in execute('SELECT id FROM course_sections WHERE assessment_scheme_id IS'
            ' NULL ORDER BY id').all():
        scheme_id = execute('INSERT INTO assessment_schemes (owner_section_id) VALUES (:id)'
            ' RETURNING id', id=section_id).scalar_one()
        for position, kind in enumerate(('exercises', 'concepts')):
            execute('INSERT INTO assessment_components (scheme_id, position, kind, weight)'
                ' VALUES (:scheme_id, :position, :kind, 0)', scheme_id=scheme_id,
                position=position, kind=kind)
        execute('UPDATE course_sections SET assessment_scheme_id = :scheme_id WHERE id = :id',
            scheme_id=scheme_id, id=section_id)

def replace_check(condition: str):
    """ Replace the check of the sections without a course of a repo """
    op.drop_constraint('course_sections_course_check', 'course_sections', type_='check')
    op.create_check_constraint('course_sections_course_check', 'course_sections', condition)

def upgrade():
    """ Change the schema of the previous revision to this one: the sections of the offers exist
    without a course of a repo, with a name and an assessment scheme, until their professors
    configure them, and the schemes, rubrics, and scales are of sections, not of courses. The offers
    in preparation with students are published, since their sections would hide from them """
    op.add_column('course_sections', sa.Column('configured', sa.Boolean(), nullable=False,
        server_default='true'))
    execute('UPDATE course_sections SET configured = false WHERE course_id IS NULL')
    # The one of the previous revision does not let a section without a course have a name
    replace_check('(course_id IS NULL) = (commit IS NULL)')
    name_sections()
    for table in ('rubrics', 'scales'):
        op.add_column(table, sa.Column('provided', sa.Boolean(), nullable=False,
            server_default='false'))
        execute(f'UPDATE {table} SET provided = true WHERE course_id IS NULL')
    for table in ITEM_TABLES:
        op.drop_column(table, 'course_id')
    add_schemes()
    # The changes of the rows check their keys at the end, before the tables change again
    execute('SET CONSTRAINTS ALL IMMEDIATE')
    for column in ('course_name', 'assessment_scheme_id'):
        op.alter_column('course_sections', column, nullable=False)
    execute('UPDATE plan_offers SET published_at = now() WHERE published_at IS NULL AND id IN'
        ' (SELECT offer_id FROM course_sections AS sections JOIN enrollments ON'
        ' enrollments.section_id = sections.id)')

def give_courses():
    """ Give each scheme, rubric, and scale the course of the section that made it, or else the one
    of a section or of an item that uses it, and stop if one has none """
    users = {
        'assessment_schemes': 'SELECT sections.course_id FROM course_sections AS sections WHERE'
            ' sections.assessment_scheme_id = items.id UNION ALL SELECT schemes.course_id FROM'
            ' assessment_components AS components JOIN assessment_schemes AS schemes ON schemes.id'
            ' = components.scheme_id WHERE components.breakdown_id = items.id',
        'rubrics': 'SELECT schemes.course_id FROM assessment_components AS components JOIN'
            ' assessment_schemes AS schemes ON schemes.id = components.scheme_id WHERE'
            ' components.rubric_id = items.id',
        'scales': 'SELECT schemes.course_id FROM assessment_components AS components JOIN'
            ' assessment_schemes AS schemes ON schemes.id = components.scheme_id WHERE'
            ' components.scale_id = items.id UNION ALL SELECT rubrics.course_id FROM'
            ' rubric_criteria AS criteria JOIN rubrics ON rubrics.id = criteria.rubric_id WHERE'
            ' criteria.scale_id = items.id' }
    for table in ITEM_TABLES:
        op.add_column(table, sa.Column('course_id', sa.Integer()))
        op.create_foreign_key(f'{table}_course_id_fkey', table, 'repo_courses', ['course_id'],
            ['id'], ondelete='CASCADE')
        provided = '' if table == 'assessment_schemes' else ' AND NOT provided'
        execute(f'UPDATE {table} AS items SET course_id = (SELECT course_id FROM course_sections'
            f' WHERE id = items.owner_section_id) WHERE true{provided}')
        # Schemes nest a few levels, each one with the course of the one above it
        for _ in range(8):
            execute(f'UPDATE {table} AS items SET course_id = (SELECT min(users.course_id) FROM'
                f' ({users[table]}) AS users) WHERE course_id IS NULL{provided}')
        if execute(f'SELECT count(*) FROM {table} WHERE course_id IS NULL{provided}').scalar():
            raise RuntimeError(f'Some rows of {table} are of sections without a repo, and the'
                ' previous version needs one. Choose a repo for those sections, or delete them')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one, where a section
    without a course of a repo has no name nor scheme. It fails if somebody graded tasks in one, or
    made rubrics for it, instead of deleting them """
    if execute('SELECT count(*) FROM task_grades JOIN assessment_components AS components ON'
            ' components.id = task_grades.component_id JOIN assessment_schemes AS schemes ON'
            ' schemes.id = components.scheme_id JOIN course_sections AS sections ON sections.id ='
            ' schemes.owner_section_id WHERE sections.course_id IS NULL').scalar():
        raise RuntimeError('Some sections without a repo have grades, which the previous version'
            ' would lose. Choose a repo for them')
    for column in ('course_name', 'assessment_scheme_id'):
        op.alter_column('course_sections', column, nullable=True)
    execute('UPDATE course_sections SET course_name = NULL, assessment_scheme_id = NULL WHERE'
        ' course_id IS NULL')
    # The schemes of those sections, and then the ones that broke down their components
    for _ in range(8):
        execute('DELETE FROM assessment_schemes AS schemes USING course_sections AS sections WHERE'
            ' sections.id = schemes.owner_section_id AND sections.course_id IS NULL AND NOT EXISTS'
            ' (SELECT 1 FROM course_sections WHERE assessment_scheme_id = schemes.id) AND NOT'
            ' EXISTS (SELECT 1 FROM assessment_components WHERE breakdown_id = schemes.id)')
    execute('SET CONSTRAINTS ALL IMMEDIATE')
    give_courses()
    op.alter_column('assessment_schemes', 'course_id', nullable=False)
    for table in ('rubrics', 'scales'):
        op.drop_column(table, 'provided')
    replace_check('(course_id IS NULL) = (commit IS NULL)'
        ' AND (course_id IS NULL) = (course_name IS NULL)'
        ' AND (course_id IS NULL) = (assessment_scheme_id IS NULL)')
    op.drop_column('course_sections', 'configured')
