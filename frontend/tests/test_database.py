""" The database: the migrations of migrations/ build the schema of the models, both ways, with the
names of their constraints, the data steps of their migrations (the grading schemes of the sections
stored before them, which become assessment schemes), and the data of users is deleted with them.
The migrations run as make database runs them, in their own process (flask db), on a second
temporary database. See "Database" and "Migrations" in design/readme.adoc """
import os
import subprocess
import sys

import pytest
import sqlalchemy

import conftest
from db import db

@pytest.fixture(name='empty_database')
def fixture_empty_database(test_database, tmp_path):
    """ Return a function that runs a command of flask db on a new empty database, and the engine
    of that database. The database is dropped after the test """
    name = f'{conftest.DATABASE_NAME}_m'
    uri = test_database.set(database=name)
    server = sqlalchemy.create_engine(conftest.SERVER_URI, isolation_level='AUTOCOMMIT')
    with server.connect() as connection:
        connection.execute(sqlalchemy.text(f'CREATE DATABASE "{name}"'))
    config = tmp_path / 'config.py'
    conftest.write_config(str(config), { **conftest.SETTINGS,
        'SQLALCHEMY_DATABASE_URI': uri.render_as_string(hide_password=False) })
    engine = sqlalchemy.create_engine(uri)
    def flask_db(*args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, '-m', 'flask', '--app', 'main', 'db', *args],
            cwd=conftest.SOURCE_FOLDER, capture_output=True, text=True,
            timeout=conftest.MIGRATION_TIMEOUT, check=False,
            env={ **os.environ, 'VYGOJ_CONFIG': str(config) })
    yield flask_db, engine
    engine.dispose()
    with server.connect() as connection:
        connection.execute(sqlalchemy.text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    server.dispose()

def tables(engine) -> set:
    """ Return the names of the tables of the database """
    return set(sqlalchemy.inspect(engine).get_table_names())

def test_migrations_both_ways(empty_database):
    """ The migrations make every table of the models, undo them down to an empty database, and
    make them again """
    flask_db, engine = empty_database
    models = { table.name for table in db.metadata.sorted_tables }
    process = flask_db('upgrade')
    assert process.returncode == 0, process.stderr
    assert tables(engine) == models | { 'alembic_version' }
    process = flask_db('downgrade', 'base')
    assert process.returncode == 0, process.stderr
    assert tables(engine) == { 'alembic_version' }
    process = flask_db('upgrade')
    assert process.returncode == 0, process.stderr
    assert tables(engine) == models | { 'alembic_version' }

# Revision before the grading schemes of the sections, whose migration gives each section one
BEFORE_GRADING_SCHEMES = '555adfa0d94a'
# Revision before the assessment schemes, whose migration renames the grading schemes
BEFORE_ASSESSMENT_SCHEMES = '72f1a5ab3231'

# Revision before every section is in an offer: the tests of sections without one stop there
BEFORE_OFFERS_ONLY = 'c27d9e4a61b8'

# Revision before the sections that professors offer by themselves have professors
BEFORE_SECTION_PROFESSORS = 'c3e81f6a47d2'

def add_sections(engine) -> int:
    """ Add a professor, a repo of courses, a course, and two sections of it, as the revision
    BEFORE_GRADING_SCHEMES stores them. Return the id of the course """
    with engine.begin() as connection:
        user_id = connection.scalar(sqlalchemy.text("INSERT INTO users (username, fullname,"
            " roles, status, color_scheme, font, language) VALUES ('prof', 'Prof',"
            " '{professor}', 'active', 'default', 'anaheim', 'default') RETURNING id"))
        repo_id = connection.scalar(sqlalchemy.text("INSERT INTO professor_repos (user_id, url,"
            " folder) VALUES (:user_id, 'git@host:prof/courses.git', 'courses') RETURNING id"),
            { 'user_id': user_id })
        course_id = connection.scalar(sqlalchemy.text("INSERT INTO repo_courses (name, repo_id,"
            " commit, hidden) VALUES ('CI0112', :repo_id, 'abc', false) RETURNING id"),
            { 'repo_id': repo_id })
        connection.execute(sqlalchemy.text("INSERT INTO course_sections (course_id, duration,"
            " year, term, institution, campus, number, modality, self_enroll, manual_enroll, cost,"
            " currency, commit, created_at) VALUES (:course_id, 'semester', 2026, 'II', '', '',"
            " :number, 'regular', true, false, 0, 'USD', 'abc', now())"),
            [{ 'course_id': course_id, 'number': number } for number in (1, 2)])
    return course_id

def test_sections_get_a_grading_scheme(empty_database):
    """ The migration of the grading schemes gives each section stored before a scheme of its own,
    with the defaults that the pages used, and its downgrade drops them """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    course_id = add_sections(engine)
    process = flask_db('upgrade', BEFORE_ASSESSMENT_SCHEMES)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        schemes = connection.execute(sqlalchemy.text("SELECT schemes.course_id,"
            " schemes.level_points, schemes.explains_weight, schemes.applies_weight,"
            " schemes.transfers_weight, schemes.lock_minutes, (SELECT array_agg(kind || ':' ||"
            " weight ORDER BY position) FROM grading_components WHERE scheme_id = schemes.id)"
            " FROM course_sections JOIN grading_schemes AS schemes"
            " ON schemes.id = course_sections.grading_scheme_id")).all()
    assert len(schemes) == 2 and schemes[0] == schemes[1]
    assert schemes[0] == (course_id, [0, 1, 2, 3], 30, 40, 30, 120,
        ['activities:40', 'concepts:60'])
    process = flask_db('downgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    assert not { 'grading_schemes', 'grading_components' } & tables(engine)

def test_grading_schemes_become_assessment_schemes(empty_database):
    """ The migration of the assessment schemes renames the grading schemes, their components,
    their sequences, and their constraints, keeping their rows as the components of the catalog
    (the activities became the exercises later),
    with an empty description; its downgrade removes the components of tasks and renames them
    back """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_OFFERS_ONLY)
    assert process.returncode == 0, process.stderr
    assert not { 'grading_schemes', 'grading_components' } & tables(engine)
    with engine.begin() as connection:
        rows = connection.execute(sqlalchemy.text("SELECT components.scheme_id, components.kind,"
            " weight, description, name FROM course_sections JOIN assessment_components AS"
            " components"
            " ON components.scheme_id = course_sections.assessment_scheme_id"
            " ORDER BY components.scheme_id, position")).all()
        assert [row[1:] for row in rows] == [('exercises', 40, '', None),
            ('concepts', 60, '', None)] * 2
        connection.execute(sqlalchemy.text("INSERT INTO assessment_components (scheme_id,"
            " position, kind, weight, name, task_count) VALUES (:scheme_id, 2, 'tasks', 0,"
            " 'Quizzes', 3)"), { 'scheme_id': rows[0][0] })
    inspector = sqlalchemy.inspect(engine)
    checks = { check['name'] for check in inspector.get_check_constraints('assessment_components') }
    assert { 'assessment_components_kind_check', 'assessment_components_task_count_check',
        'assessment_components_counted_check', 'assessment_components_weight_check' } <= checks
    assert inspector.get_pk_constraint('assessment_schemes')['name'] == 'assessment_schemes_pkey'
    assert [key['name'] for key in inspector.get_foreign_keys('course_sections')
        if key['referred_table'] == 'assessment_schemes'] == [
        'course_sections_assessment_scheme_id_fkey']
    assert inspector.has_sequence('assessment_components_id_seq')
    process = flask_db('downgrade', BEFORE_ASSESSMENT_SCHEMES)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalar(sqlalchemy.text("SELECT array_agg(kind ORDER BY id)"
            " FROM grading_components")) == ['activities', 'concepts'] * 2

# Revision before the concepts are assessed with rubrics
BEFORE_CONCEPT_RUBRICS = '41375f6f8d4b'

def test_concepts_get_rubrics(empty_database):
    """ The migration of the rubrics of the concepts stores the ones of VygOJ, gives a rubric to the
    schemes with other weights or points, whose levels with the same points become one, and turns
    the levels of the assessments into values with the same achievement; its downgrade gives back
    the levels assessed with the rubric of VygOJ """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_CONCEPT_RUBRICS)
    assert process.returncode == 0, process.stderr
    levels = ('SELECT section_code, explains, applies, transfers FROM concept_assessments'
        ' ORDER BY id')
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text("UPDATE assessment_schemes SET level_points ="
            " '{0,0,5,10}', explains_weight = 20, applies_weight = 50 WHERE id = (SELECT"
            " assessment_scheme_id FROM course_sections WHERE number = 2)"))
        connection.execute(sqlalchemy.text("INSERT INTO concept_assessments (user_id, course,"
            " section_code, concept_code, created, updated, explains, applies, transfers,"
            " student_notes, professor_notes) SELECT id, 'CI0112', :code, 'loop', now(), now(),"
            " :explains, :applies, :transfers, '', '' FROM users"),
            [{ 'code': code, 'explains': explains, 'applies': applies, 'transfers': transfers }
                for code, explains, applies, transfers in (('2026b00001', 3, None, 1),
                ('2026b00002', 1, 2, 3), ('2025a00001', 2, 2, None),
                ('2026b00002', None, None, None))])
        before = connection.execute(sqlalchemy.text(levels)).all()
    process = flask_db('upgrade', BEFORE_OFFERS_ONLY)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalars(sqlalchemy.text('SELECT criterion_values FROM'
            ' concept_assessments ORDER BY id')).all() == [[3, None, 1], [0, 5, 10], [2, 2, None],
            None]
        rubrics = connection.execute(sqlalchemy.text("SELECT rubrics.name, provided,"
            " (SELECT array_agg(weight ORDER BY position) FROM rubric_criteria WHERE rubric_id ="
            " rubrics.id), (SELECT array_agg(value ORDER BY position) FROM scale_levels WHERE"
            " scale_id = (SELECT min(scale_id) FROM rubric_criteria WHERE rubric_id ="
            " rubrics.id)), (SELECT array_agg(number) FROM course_sections JOIN"
            " assessment_components AS components ON components.scheme_id = assessment_scheme_id"
            " WHERE rubric_id = rubrics.id) FROM rubrics ORDER BY id")).all()
        assert [tuple(row) for row in rubrics] == [
            ('Dynamic assessment', True, [30, 40, 30], [0, 1, 2, 3], None),
            (None, False, [20, 50, 30], [0, 5, 10], [2])]
    process = flask_db('downgrade', BEFORE_CONCEPT_RUBRICS)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        after = connection.execute(sqlalchemy.text(levels)).all()
    assert [after[0], after[2]] == [before[0], before[2]]
    assert [tuple(row[1:]) for row in (after[1], after[3])] == [(None, None, None)] * 2

# Revision before the academic units, when each section had the name of its institution
BEFORE_ACADEMIC_UNITS = 'ff25a93fc003'
# The one before the calendars of the institutions
BEFORE_INSTITUTION_CALENDARS = 'a4c91e7d2b58'

def test_institutions_become_academic_units(empty_database):
    """ The migration of the academic units makes an institution of each name that the sections had,
    without regard to case nor spaces, which offers them, and takes the director role, which only
    the heads of units have. Its downgrade gives the sections the names of their institutions, also
    the ones offered by units inside them """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_ACADEMIC_UNITS)
    assert process.returncode == 0, process.stderr
    copy = sqlalchemy.text('INSERT INTO course_sections (course_id, duration, year, term, campus,'
        ' number, modality, self_enroll, manual_enroll, cost, currency, commit, created_at,'
        ' assessment_scheme_id, institution) SELECT course_id, duration, year, term, campus,'
        ' :number, modality, self_enroll, manual_enroll, cost, currency, commit, created_at,'
        ' assessment_scheme_id, :institution FROM course_sections WHERE number = 1')
    with engine.begin() as connection:
        connection.execute(copy, [{ 'number': number, 'institution': name } for number, name in (
            (3, 'Universidad de Costa Rica'), (4, ' universidad de costa rica '), (5, 'UNA'))])
        connection.execute(sqlalchemy.text("INSERT INTO users (username, fullname, roles, status,"
            " color_scheme, font, language) VALUES ('dora', 'Dora', '{director}', 'active',"
            " 'default', 'anaheim', 'default'), ('dan', 'Dan', '{professor,director,admin}',"
            " 'active', 'default', 'anaheim', 'default')"))
    process = flask_db('upgrade', BEFORE_INSTITUTION_CALENDARS)
    assert process.returncode == 0, process.stderr
    names = ('SELECT number, lower(academic_units.name) FROM course_sections LEFT JOIN'
        ' academic_units ON academic_units.id = unit_id ORDER BY number')
    with engine.begin() as connection:
        assert [tuple(row) for row in connection.execute(sqlalchemy.text(names))] == [(1, None),
            (2, None), (3, 'universidad de costa rica'), (4, 'universidad de costa rica'),
            (5, 'una')]
        assert connection.scalar(sqlalchemy.text('SELECT count(*) FROM academic_units')) == 2
        assert connection.scalars(sqlalchemy.text('SELECT roles FROM users ORDER BY id')).all() \
            == [['professor'], ['student'], ['professor', 'admin']]
        connection.execute(sqlalchemy.text("WITH school AS (INSERT INTO academic_units (parent_id,"
            " name) SELECT id, 'Informática' FROM academic_units WHERE name = 'UNA' RETURNING id)"
            ' UPDATE course_sections SET unit_id = school.id FROM school WHERE number = 1'))
    process = flask_db('downgrade', BEFORE_ACADEMIC_UNITS)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        rows = connection.execute(sqlalchemy.text('SELECT number, lower(institution) FROM'
            ' course_sections ORDER BY number')).all()
    assert [tuple(row) for row in rows] == [(1, 'una'), (2, ''),
        (3, 'universidad de costa rica'), (4, 'universidad de costa rica'), (5, 'una')]
    assert 'academic_units' not in tables(engine)

# Revision before the sections could have several units, when each one had one, or its institution
BEFORE_SECTION_UNITS = 'c5a9e2b7084d'
SECTION_UNITS = 'e83b5d0c6f17'

def test_sections_in_several_units(empty_database):
    """ The migration takes the institution of each section from the tree of its unit, which stays
    as its only one, unless it was the institution. Its downgrade keeps the first unit """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_SECTION_UNITS)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text('INSERT INTO academic_units (id, parent_id, name,'
            " skips_holy_week) VALUES (1, NULL, 'UNA', false), (2, NULL, 'UCR', false),"
            " (3, 2, 'Engineering', false), (4, 3, 'Computing', false)"))
        connection.execute(sqlalchemy.text('INSERT INTO course_sections (course_id, duration, year,'
            ' term, campus, number, modality, self_enroll, manual_enroll, cost, currency, commit,'
            ' created_at, assessment_scheme_id) SELECT course_id, duration, year, term, campus, 3,'
            ' modality, self_enroll, manual_enroll, cost, currency, commit, created_at,'
            ' assessment_scheme_id FROM course_sections WHERE number = 1'))
        connection.execute(sqlalchemy.text('UPDATE course_sections SET unit_id ='
            ' CASE number WHEN 1 THEN 4 WHEN 2 THEN 1 END'))
    process = flask_db('upgrade', SECTION_UNITS)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        rows = connection.execute(sqlalchemy.text('SELECT number, institution_id, unit_id, position'
            ' FROM course_sections LEFT JOIN section_units ON section_id = id ORDER BY number'))
        assert [tuple(row) for row in rows] == [(1, 2, 4, 0), (2, 1, None, None),
            (3, None, None, None)]
        connection.execute(sqlalchemy.text('INSERT INTO section_units (section_id, unit_id,'
            ' position) SELECT id, 3, 1 FROM course_sections WHERE number = 1'))
    process = flask_db('downgrade', BEFORE_SECTION_UNITS)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        rows = connection.execute(sqlalchemy.text('SELECT number, unit_id FROM course_sections'
            ' ORDER BY number')).all()
    assert [tuple(row) for row in rows] == [(1, 4), (2, 1), (3, None)]
    assert 'section_units' not in tables(engine)

# Revision before the students could repeat a course, and the one of that migration
BEFORE_REPEATED_COURSES = '59d2b7f41ce3'
REPEATED_COURSES = '6c0b9e4d71fa'

# Revision before several repos could have the same course
BEFORE_COURSE_REPOS = '5d92b7e4c1a6'

def test_owners_become_professors(empty_database):
    """ The migration of the professors of every section makes the owner of the repo of the course
    the professor of the sections without professors, and its downgrade takes them back """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    rows = sqlalchemy.text('SELECT section_id, user_id, position FROM section_professors'
        ' ORDER BY section_id')
    process = flask_db('upgrade', BEFORE_SECTION_PROFESSORS)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        first, second = connection.scalars(sqlalchemy.text(
            'SELECT id FROM course_sections ORDER BY id'))
        owner_id = connection.scalar(sqlalchemy.text('SELECT id FROM users'))
        other_id = connection.scalar(sqlalchemy.text("INSERT INTO users (username, fullname,"
            " roles, status, color_scheme, font, language) VALUES ('ann', 'Ann',"
            " '{professor}', 'active', 'default', 'anaheim', 'default') RETURNING id"))
        connection.execute(sqlalchemy.text('INSERT INTO section_professors (section_id, user_id,'
            ' position) VALUES (:section_id, :user_id, 0)'),
            { 'section_id': second, 'user_id': other_id })
    process = flask_db('upgrade', BEFORE_OFFERS_ONLY)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert [tuple(row) for row in connection.execute(rows)] \
            == [(first, owner_id, 0), (second, other_id, 0)]
    process = flask_db('downgrade', BEFORE_SECTION_PROFESSORS)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert not connection.execute(rows).all()

def test_several_repos_with_the_same_course(empty_database):
    """ The migration that lets several repos have the same course gives the sections the name of
    theirs. Its downgrade keeps the course of the repo with sections, not the last one """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    course_id = add_sections(engine)
    process = flask_db('upgrade', BEFORE_OFFERS_ONLY)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        assert connection.scalars(sqlalchemy.text(
            'SELECT course_name FROM course_sections')).all() == ['CI0112', 'CI0112']
        repo_id = connection.scalar(sqlalchemy.text("INSERT INTO professor_repos (user_id, url,"
            " folder) SELECT id, 'git@host:prof/other.git', 'other' FROM users RETURNING id"))
        connection.execute(sqlalchemy.text("INSERT INTO repo_courses (name, repo_id, commit,"
            " hidden) VALUES ('CI0112', :repo_id, 'def', false)"), { 'repo_id': repo_id })
    process = flask_db('downgrade', BEFORE_COURSE_REPOS)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalars(sqlalchemy.text('SELECT id FROM repo_courses')).all() \
            == [course_id]
        assert connection.scalar(sqlalchemy.text('SELECT count(*) FROM course_sections')) == 2

def test_enrollments_of_repeated_courses(empty_database):
    """ The migration that lets students repeat courses keeps their enrollments, and its downgrade
    keeps only the last one of each course, with the course again """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    course_id = add_sections(engine)
    process = flask_db('upgrade', BEFORE_REPEATED_COURSES)
    assert process.returncode == 0, process.stderr
    # The professor, the only user, is a student of both sections
    first, second = 'SELECT min(id) FROM course_sections', 'SELECT max(id) FROM course_sections'
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text('INSERT INTO enrollments (user_id, course_id,'
            f' section_id, enrolled_at) SELECT id, :course_id, ({first}), now() FROM users'),
            { 'course_id': course_id })
    process = flask_db('upgrade', REPEATED_COURSES)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text('INSERT INTO enrollments (user_id, section_id,'
            f' enrolled_at) SELECT id, ({second}), now() FROM users'))
        assert connection.scalar(sqlalchemy.text('SELECT count(*) FROM enrollments')) == 2
    process = flask_db('downgrade', BEFORE_REPEATED_COURSES)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        rows = connection.execute(sqlalchemy.text('SELECT course_id,'
            f' section_id = ({second}) FROM enrollments')).all()
    assert [tuple(row) for row in rows] == [(course_id, True)]

# Revision before the students who withdraw are kept, and the one of its migration
BEFORE_WITHDRAWALS = '3d7f0b92c5ae'
WITHDRAWALS = '5c2e8d1a9f46'

def test_enrollments_of_who_may_withdraw(empty_database):
    """ The migration that keeps the students who withdraw takes as enrolled by themselves the
    ones of the sections with self-enrollment without data of a list, and its downgrade deletes
    the ones who withdrew """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_WITHDRAWALS)
    assert process.returncode == 0, process.stderr
    first, second = 'SELECT min(id) FROM course_sections', 'SELECT max(id) FROM course_sections'
    names = sqlalchemy.text('SELECT username FROM users JOIN enrollments'
        ' ON enrollments.user_id = users.id WHERE self_enrolled ORDER BY username')
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text(
            f'UPDATE course_sections SET self_enroll = (id = ({first}))'))
        connection.execute(sqlalchemy.text('INSERT INTO users (username, fullname, roles, status,'
            " color_scheme, font, language) SELECT name, name, '{student}', 'active', 'default',"
            " 'anaheim', 'default' FROM unnest(ARRAY['ann', 'bob', 'eva']) AS name"))
        for username, section, code in (('ann', first, ''), ('bob', first, 'B1'),
                ('eva', second, '')):
            connection.execute(sqlalchemy.text('INSERT INTO enrollments (user_id, section_id,'
                f' enrollment_type, student_code, enrolled_at) SELECT id, ({section}), \'\','
                ' :code, now() FROM users WHERE username = :username'),
                { 'code': code, 'username': username })
    process = flask_db('upgrade', WITHDRAWALS)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        assert connection.scalars(names).all() == ['ann']
        connection.execute(sqlalchemy.text('UPDATE enrollments SET withdrawn_at = now()'
            " WHERE user_id = (SELECT id FROM users WHERE username = 'ann')"))
    process = flask_db('downgrade', BEFORE_WITHDRAWALS)
    assert process.returncode == 0, process.stderr
    columns = { column['name'] for column in sqlalchemy.inspect(engine).get_columns('enrollments') }
    assert not columns & { 'self_enrolled', 'withdrawn_at', 'self_withdrawn' }
    with engine.connect() as connection:
        assert connection.scalar(sqlalchemy.text('SELECT count(*) FROM enrollments')) == 2

# Revision before the director role was the one of the administrative staff, and the one of its
# migration
BEFORE_STAFF = '2d7c6e90ab4f'
STAFF = '7be1d40f93a8'

def test_directors_become_staff(empty_database):
    """ The migration renames the director role in the roles of each user, in the same place, and
    its downgrade gives it its name back """
    flask_db, engine = empty_database
    roles = sqlalchemy.text('SELECT roles FROM users ORDER BY id')
    process = flask_db('upgrade', BEFORE_STAFF)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text("INSERT INTO users (username, fullname, roles, status,"
            " color_scheme, font, language) VALUES ('dora', 'Dora', '{professor,director,admin}',"
            " 'active', 'default', 'anaheim', 'default'), ('dan', 'Dan', '{student}', 'active',"
            " 'default', 'anaheim', 'default')"))
    for command, revision, name in (('upgrade', STAFF, 'staff'),
            ('downgrade', BEFORE_STAFF, 'director')):
        process = flask_db(command, revision)
        assert process.returncode == 0, process.stderr
        with engine.connect() as connection:
            assert connection.scalars(roles).all() == [['professor', name, 'admin'], ['student']]

# Revision before the units that teach the courses of the study plans, and the one of its migration
BEFORE_TEACHING_UNITS = '3b7e9a52c4d1'
TEACHING_UNITS = 'c5e08d17b9a4'

# Revision before the sections of the offers exist without a repo
BEFORE_NO_REPO = '8f1c6b3e9a52'
# The last revision whose schemes, rubrics, and scales are only of sections
BEFORE_TEAM_SCHEMES = '6e2a9d4c7b18'

def add_offered_sections(connection, *numbers: int):
    """ Add an offer in preparation of the course CI-0112 of an institution, with sections of the
    given numbers, a student of the first one, and a rubric without course, as the revision
    BEFORE_NO_REPO stores them """
    for statement in (
            """INSERT INTO academic_units (id, name, skips_holy_week, course_prefixes)
                VALUES (1, 'UCR', false, '{}')""",
            """INSERT INTO degrees (id, unit_id, institution_id, code, level, title) VALUES
                (1, 1, 1, '4207', 'bachelor', 'x')""",
            """INSERT INTO study_plans (id, degree_id, code, title, start_term) VALUES
                (1, 1, '1', '', '')""",
            """INSERT INTO institution_courses (id, institution_id, code, name, unit_id) VALUES
                (1, 1, 'CI-0112', 'x', 1)""",
            """INSERT INTO plan_offers (id, plan_id, year, term, duration) VALUES
                (1, 1, 2027, 'I', 'semester')"""):
        connection.execute(sqlalchemy.text(statement))
    ids = [connection.scalar(sqlalchemy.text("INSERT INTO course_sections (offer_id,"
        " offered_course_id, duration, year, term, campus, campus_code, number, modality,"
        " self_enroll, manual_enroll, cost, currency, created_at) VALUES (1, 1, 'semester', 2027,"
        " 'I', '', 0, :number, 'regular', true, false, 0, 'USD', now()) RETURNING id"),
        { 'number': number }) for number in numbers]
    connection.execute(sqlalchemy.text("INSERT INTO enrollments (user_id, section_id, enrolled_at)"
        " SELECT id, :section_id, now() FROM users"), { 'section_id': ids[0] })

def test_offered_sections_exist_without_repo(empty_database):
    """ The migration gives the sections that nobody opened the name of their course, a scheme whose
    exercises and concepts weigh nothing, and leaves them to configure, publishes the offers with
    students, and tells the rubric and scale of VygOJ. Its downgrade takes it back """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_NO_REPO)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        add_offered_sections(connection, 1, 2)
    process = flask_db('upgrade', BEFORE_OFFERS_ONLY)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert [tuple(row) for row in connection.execute(sqlalchemy.text('SELECT course_name,'
            ' course_id IS NULL, configured, (SELECT array_agg(weight ORDER BY position) FROM'
            ' assessment_components WHERE scheme_id = assessment_scheme_id) FROM course_sections'
            ' ORDER BY id'))] == [('CI0112', False, True, [40, 60])] * 2 \
                + [('CI0112', True, False, [0, 0])] * 2
        assert connection.scalar(sqlalchemy.text(
            'SELECT count(*) FROM plan_offers WHERE published_at IS NOT NULL')) == 1
        for table in ('rubrics', 'scales'):
            assert connection.scalars(sqlalchemy.text(f'SELECT provided FROM {table}')).all() \
                == [True], table
    process = flask_db('downgrade', BEFORE_NO_REPO)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalar(sqlalchemy.text('SELECT count(*) FROM course_sections WHERE'
            ' course_name IS NULL AND assessment_scheme_id IS NULL')) == 2
        assert connection.scalar(sqlalchemy.text('SELECT count(*) FROM assessment_schemes')) == 2

def test_downgrade_of_the_schemes_of_teams(empty_database):
    """ The downgrade of the migration that lets the teams own schemes gives the ones of each team
    to its first section, since the previous revision only has the ones of sections """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_NO_REPO)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        add_offered_sections(connection, 1, 2)
    process = flask_db('upgrade', BEFORE_OFFERS_ONLY)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        first, second = connection.execute(sqlalchemy.text('SELECT id, assessment_scheme_id FROM'
            ' course_sections WHERE offer_id IS NOT NULL ORDER BY id'))
        connection.execute(sqlalchemy.text(
            "INSERT INTO teaching_teams (id, course_id, year, term) VALUES (1, 1, 2027, 'I')"))
        connection.execute(sqlalchemy.text('UPDATE assessment_schemes SET owner_section_id = NULL,'
            ' owner_team_id = 1 WHERE id = :id'), { 'id': second[1] })
    # An item has a single owner
    with pytest.raises(sqlalchemy.exc.IntegrityError), engine.begin() as connection:
        connection.execute(sqlalchemy.text(
            'UPDATE assessment_schemes SET owner_section_id = 1 WHERE owner_team_id = 1'))
    process = flask_db('downgrade', BEFORE_TEAM_SCHEMES)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalar(sqlalchemy.text('SELECT owner_section_id FROM assessment_schemes'
            ' WHERE id = :id'), { 'id': second[1] }) == first[0]

# Revision before the offers of free courses, and the one of its migration
BEFORE_FREE_OFFERS = '7c40e9b2f8d1'
FREE_OFFERS = 'e52b8d3f7a14'

def test_free_offers(empty_database):
    """ The migration tells the sections of the offers of free courses, whose teams are apart from
    the other ones of their courses, and lets those offers have no term. Its downgrade leaves one
    team in each term """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_NO_REPO)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        add_offered_sections(connection, 1)
    process = flask_db('upgrade', BEFORE_FREE_OFFERS)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text("UPDATE degrees SET level = 'free'"))
    process = flask_db('upgrade', FREE_OFFERS)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        assert connection.execute(sqlalchemy.text('SELECT DISTINCT is_free, offer_id IS NOT NULL'
            ' FROM course_sections ORDER BY is_free')).all() == [(False, False), (True, True)]
        connection.execute(sqlalchemy.text("INSERT INTO teaching_teams (id, course_id, year, term,"
            " is_free) VALUES (1, 1, 2027, 'I', true), (2, 1, 2027, 'I', false),"
            " (3, 1, 0, '', true)"))
        connection.execute(sqlalchemy.text("UPDATE plan_offers SET year = 0, term = ''"))
    for statement in ("UPDATE plan_offers SET term = 'I'",
            'UPDATE course_sections SET is_free = true',
            "INSERT INTO teaching_teams (course_id, year, term, is_free) VALUES (1, 0, '', true)"):
        with pytest.raises(sqlalchemy.exc.IntegrityError), engine.begin() as connection:
            connection.execute(sqlalchemy.text(statement))
    process = flask_db('downgrade', BEFORE_FREE_OFFERS)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalars(sqlalchemy.text(
            'SELECT id FROM teaching_teams ORDER BY id')).all() == [2, 3]

# Revision before the service courses of the units, and the one of its migration
BEFORE_SERVICE_COURSES = '3f9c62e8a0d4'
SERVICE_COURSES = 'b6d1f04c93e7'

def test_service_courses(empty_database):
    """ The migration lets a unit have a degree of service courses beside the one of free courses,
    and only one of each. Its downgrade makes careers of the former """
    flask_db, engine = empty_database
    process = flask_db('upgrade', SERVICE_COURSES)
    assert process.returncode == 0, process.stderr
    add = sqlalchemy.text("INSERT INTO degrees (unit_id, institution_id, code, level, title)"
        " VALUES (1, 1, :code, :level, 'x')")
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text("INSERT INTO academic_units (id, name, skips_holy_week,"
            " course_prefixes) VALUES (1, 'UCR', false, '{}')"))
        connection.execute(add, [{ 'code': level, 'level': level }
            for level in ('bachelor', 'free', 'service')])
        connection.execute(add, { 'code': '1', 'level': 'bachelor' })
    for level in ('free', 'service'):
        with pytest.raises(sqlalchemy.exc.IntegrityError), engine.begin() as connection:
            connection.execute(add, { 'code': '2', 'level': level })
    process = flask_db('downgrade', BEFORE_SERVICE_COURSES)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalars(sqlalchemy.text(
            "SELECT level FROM degrees WHERE code IN ('free', 'service') ORDER BY code")).all() \
            == ['free', 'bachelor']

# Revision before the study plans tell who enrolls, and the one of its migration
BEFORE_ADMISSION = '2c7a94e1b6f5'
ADMISSION = '4d8a1c6e92f7'

def test_study_plans_tell_who_enrolls(empty_database):
    """ The migration gives a kind to the sections and teams, and takes the self-enrollment and the
    password from the regular sections of the offers, but not from the free ones nor from the ones
    out of the offers. Its downgrade makes careers of the complementary courses, whose teams are
    the ones of the other sections, and opens the sections of the offers again """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_NO_REPO)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        add_offered_sections(connection, 1)
    process = flask_db('upgrade', BEFORE_ADMISSION)
    assert process.returncode == 0, process.stderr
    kinds = sqlalchemy.text('SELECT DISTINCT offer_id IS NOT NULL, kind, self_enroll, password'
        ' FROM course_sections ORDER BY 1')
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text(
            "UPDATE course_sections SET self_enroll = true, password = 'secret'"))
        connection.execute(sqlalchemy.text("INSERT INTO teaching_teams (id, course_id, year, term,"
            " is_free) VALUES (1, 1, 2027, 'I', true), (2, 1, 2027, 'I', false)"))
    process = flask_db('upgrade', ADMISSION)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        assert connection.execute(kinds).all() == [(False, 'regular', True, 'secret'),
            (True, 'regular', False, None)]
        assert connection.scalars(sqlalchemy.text(
            'SELECT kind FROM teaching_teams ORDER BY id')).all() == ['free', 'regular']
        connection.execute(sqlalchemy.text("INSERT INTO teaching_teams (id, course_id, year, term,"
            " kind) VALUES (3, 1, 2027, 'I', 'complementary'), (4, 1, 2028, 'I',"
            " 'complementary')"))
        connection.execute(sqlalchemy.text("UPDATE degrees SET level = 'complementary'"))
    for statement in ("UPDATE course_sections SET kind = 'free'",
            'UPDATE course_sections SET self_enroll = true',
            "UPDATE course_sections SET password = 'x'",
            "INSERT INTO degrees (unit_id, institution_id, code, level, title) SELECT unit_id,"
            " institution_id, 'x', level, 'x' FROM degrees"):
        with pytest.raises(sqlalchemy.exc.IntegrityError), engine.begin() as connection:
            connection.execute(sqlalchemy.text(statement))
    process = flask_db('downgrade', BEFORE_ADMISSION)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.execute(sqlalchemy.text('SELECT DISTINCT is_free, self_enroll'
            ' FROM course_sections')).all() == [(False, True)]
        assert connection.execute(sqlalchemy.text(
            'SELECT id, is_free FROM teaching_teams ORDER BY id')).all() == [(1, True), (2, False),
            (4, False)]
        assert connection.scalars(sqlalchemy.text('SELECT DISTINCT level FROM degrees')).all() == \
            ['bachelor']

def test_sections_with_the_same_code_stop_the_migration(empty_database):
    """ The migration stops, and tells which, if a section that nobody opened has the code of one of
    a repo, since both would be the same one """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_GRADING_SCHEMES)
    assert process.returncode == 0, process.stderr
    add_sections(engine)
    process = flask_db('upgrade', BEFORE_NO_REPO)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        add_offered_sections(connection, 1)
        connection.execute(sqlalchemy.text(
            "UPDATE course_sections SET year = 2027, term = 'I', campus_code = 0"))
    process = flask_db('upgrade')
    assert process.returncode != 0 and 'CI0112 2027 I 0 1' in process.stderr
    with engine.connect() as connection:
        assert connection.scalar(sqlalchemy.text(
            'SELECT version_num FROM alembic_version')) == BEFORE_NO_REPO

def test_courses_get_the_units_that_teach_them(empty_database):
    """ The migration gives each course and slot of a study plan the unit of the plan, and its
    downgrade tells the ones of other units by their kind """
    flask_db, engine = empty_database
    process = flask_db('upgrade', BEFORE_TEACHING_UNITS)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        for statement in (
                """INSERT INTO academic_units (id, name, parent_id, skips_holy_week) VALUES
                    (1, 'UCR', NULL, false), (2, 'ECCI', 1, false), (3, 'EIE', 1, false)""",
                """INSERT INTO degrees (id, unit_id, institution_id, code, level, title) VALUES
                    (1, 2, 1, '4207', 'bachelor', 'x'), (2, 3, 1, '4208', 'bachelor', 'x')""",
                """INSERT INTO study_plans (id, degree_id, code, title, start_term) VALUES
                    (1, 1, '1', '', ''), (2, 2, '1', '', '')""",
                """INSERT INTO institution_courses (id, institution_id, code, name) VALUES
                    (1, 1, 'CI-0110', 'x'), (2, 1, 'MA-0291', 'x'), (3, 1, 'IE-0117', 'x')""",
                """INSERT INTO plan_courses (plan_id, course_id, slot_code, slot_name, credits,
                    kind, term, position) VALUES (1, 1, '', '', 4, 'own', 1, 0),
                    (1, 2, '', '', 4, 'mathematics', 1, 1), (2, 2, '', '', 4, 'service', 1, 0),
                    (2, 3, '', '', 4, 'own', 1, 1), (2, NULL, 'OPT-', 'x', 4, 'elective', 1, 2)"""):
            connection.execute(sqlalchemy.text(statement))
    process = flask_db('upgrade', TEACHING_UNITS)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        assert connection.scalars(sqlalchemy.text(
            'SELECT unit_id FROM institution_courses ORDER BY id')).all() == [2, 2, 3]
        assert connection.scalars(sqlalchemy.text(
            'SELECT slot_unit_id FROM plan_courses ORDER BY id')).all() == [None] * 4 + [3]
        assert connection.scalar(sqlalchemy.text(
            'SELECT course_prefixes FROM academic_units WHERE id = 2')) == []
        connection.execute(sqlalchemy.text('UPDATE plan_courses SET slot_unit_id = 1'
            " WHERE slot_code <> ''"))
    process = flask_db('downgrade', BEFORE_TEACHING_UNITS)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalars(sqlalchemy.text('SELECT kind FROM plan_courses ORDER BY id')) \
            .all() == ['own', 'own', 'service', 'own', 'service']

# Revision before the emphases and electives of the study plans
BEFORE_EMPHASES = 'e7a2f90b6d38'

def test_downgrade_of_the_emphases(empty_database):
    """ The downgrade of the emphases deletes what the previous schema cannot have: the electives,
    and the courses that are again in a plan """
    flask_db, engine = empty_database
    process = flask_db('upgrade')
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        for statement in (
                """INSERT INTO academic_units (id, name, skips_holy_week, course_prefixes)
                    VALUES (1, 'UCR', false, '{}')""",
                """INSERT INTO degrees (id, unit_id, institution_id, code, level, title) VALUES
                    (1, 1, 1, '4207', 'bachelor', 'x')""",
                """INSERT INTO study_plans (id, degree_id, code, title, start_term) VALUES
                    (1, 1, '1', '', ''), (2, 1, '2', '', '')""",
                """INSERT INTO institution_courses (id, institution_id, code, name, unit_id) VALUES
                    (1, 1, 'CI-0110', 'x', 1), (2, 1, 'CI-0124', 'x', 1)""",
                """INSERT INTO plan_courses (id, plan_id, course_id, slot_code, slot_name,
                    slot_unit_id, credits, term, position, requisites, corequisites) VALUES
                    (1, 1, 1, '', '', NULL, 4, NULL, 0, '', ''),
                    (2, 1, 2, '', '', NULL, 4, 5, 0, '', ''),
                    (3, 1, 2, '', '', NULL, 4, 6, 0, '', ''),
                    (4, 2, 2, '', '', NULL, 4, 1, 0, '', ''),
                    (5, 1, NULL, 'OPT-', 'x', 1, 4, 1, 0, '', ''),
                    (6, 1, NULL, 'OPT-', 'x', 1, 4, 1, 1, '', '')""",
                "INSERT INTO plan_emphases (id, plan_id, name) VALUES (1, 1, 'x'), (2, 1, 'y')",
                "INSERT INTO plan_course_emphases VALUES (2, 1), (3, 2)"):
            connection.execute(sqlalchemy.text(statement))
    process = flask_db('downgrade', BEFORE_EMPHASES)
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalars(sqlalchemy.text('SELECT id FROM plan_courses ORDER BY id')) \
            .all() == [2, 4, 5, 6]

def test_every_section_in_an_offer(empty_database):
    """ The migration stops, and names the sections, while one is in no offer. Then the ones of the
    offers take the institution of their study plan, none is regular with self-enrollment, and the
    course of a repo with sections is not deleted. Its downgrade lets sections have no offer """
    flask_db, engine = empty_database
    for revision, add in ((BEFORE_GRADING_SCHEMES, add_sections),
            (BEFORE_NO_REPO, lambda engine: None)):
        process = flask_db('upgrade', revision)
        assert process.returncode == 0, process.stderr
        add(engine)
    with engine.begin() as connection:
        add_offered_sections(connection, 1, 2)
    process = flask_db('upgrade', BEFORE_OFFERS_ONLY)
    assert process.returncode == 0, process.stderr
    process = flask_db('upgrade')
    assert process.returncode != 0
    assert 'These sections are in no offer of an academic unit: CI0112 2026-II, campus 00,' \
        ' section 001 (id 1), CI0112 2026-II, campus 00, section 002 (id 2). With' in process.stderr
    with engine.begin() as connection:
        assert connection.scalar(sqlalchemy.text('SELECT count(*) FROM course_sections WHERE'
            ' institution_id IS NULL')) == 4
        connection.execute(sqlalchemy.text('DELETE FROM course_sections WHERE id = 1'))
        connection.execute(sqlalchemy.text("UPDATE course_sections SET self_enroll = false,"
            " offer_id = 1, offered_course_id = 1 WHERE id = 2"))
    process = flask_db('upgrade')
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalars(sqlalchemy.text(
            'SELECT institution_id FROM course_sections')).all() == [1] * 3
    for statement in ('DELETE FROM repo_courses', 'UPDATE course_sections SET offer_id = NULL',
            'UPDATE course_sections SET self_enroll = true',
            "UPDATE course_sections SET password = 'x'"):
        with pytest.raises(sqlalchemy.exc.IntegrityError), engine.begin() as connection:
            connection.execute(sqlalchemy.text(statement))
    process = flask_db('downgrade', BEFORE_OFFERS_ONLY)
    assert process.returncode == 0, process.stderr
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text('UPDATE course_sections SET offer_id = NULL,'
            ' offered_course_id = NULL, self_enroll = true WHERE id = 2'))
        connection.execute(sqlalchemy.text('DELETE FROM repo_courses'))
        assert connection.scalar(sqlalchemy.text('SELECT count(*) FROM course_sections')) == 2

# Revision before the single sign-on providers are of an institution
BEFORE_SSO_INSTITUTIONS = '9d2a6e4b7c58'

def test_providers_get_their_institution(empty_database):
    """ The migration stops if it cannot tell the institution of the providers, and else gives them
    the only one. The identities take the email of their user, if only one may have linked them """
    flask_db, engine = empty_database
    assert flask_db('upgrade', BEFORE_SSO_INSTITUTIONS).returncode == 0
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text("INSERT INTO sso_providers (alias, name, status,"
            " discovery_url, client_id, scopes, email_claim, trust_emails, allow_new_users,"
            " professor_claim, professor_values) VALUES ('ucr', 'UCR', 'active', 'https://x', 'x',"
            " 'openid', 'email', false, true, '', '')"))
        for number, (username, email) in enumerate((('Ana@ucr.ac.cr', 'ana@ucr.ac.cr'),
                ('bob', 'Bob@ucr.ac.cr'), ('eve@ucr.ac.cr', None), ('joe@ucr.ac.cr', 'joe@x.cr'),
                ('kim', None))):
            connection.execute(sqlalchemy.text("INSERT INTO users (id, username, email, fullname,"
                " roles, status, color_scheme, font, language) VALUES (:id, :username, :email, 'x',"
                " '{student}', 'active', 'default', 'anaheim', 'default')"),
                { 'id': number + 1, 'username': username, 'email': email })
            connection.execute(sqlalchemy.text("INSERT INTO user_identities (user_id, provider,"
                " issuer, subject) VALUES (:id, :provider, 'https://x', :id)"),
                { 'id': number + 1, 'provider': 'ucr' if number else 'deleted' })
    process = flask_db('upgrade')
    assert process.returncode != 0 and 'There are 0 institutions' in process.stderr
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text("INSERT INTO academic_units (id, name, course_prefixes,"
            " skips_holy_week) VALUES (7, 'UCR', '{}', false)"))
    process = flask_db('upgrade')
    assert process.returncode == 0, process.stderr
    with engine.connect() as connection:
        assert connection.scalar(sqlalchemy.text('SELECT institution_id FROM sso_providers')) == 7
        assert connection.execute(sqlalchemy.text('SELECT institution_id, email, verified_at FROM'
            ' user_identities ORDER BY user_id')).all() == [(None, 'ana@ucr.ac.cr', None),
            (7, 'bob@ucr.ac.cr', None), (7, 'eve@ucr.ac.cr', None), (7, None, None),
            (7, None, None)]
    process = flask_db('downgrade', BEFORE_SSO_INSTITUTIONS)
    assert process.returncode == 0, process.stderr

def test_upgrade_of_an_updated_database(empty_database):
    """ A database that is up to date does not change """
    flask_db, _ = empty_database
    assert flask_db('upgrade').returncode == 0
    process = flask_db('upgrade')
    assert process.returncode == 0 and 'Running upgrade' not in process.stderr

def test_models_match_the_migrations(test_database):
    """ The models have no change that lacks its migration (make migration would write none) """
    assert test_database
    process = conftest.flask_db('check')
    assert process.returncode == 0, process.stdout + process.stderr

def test_one_head():
    """ Migrations form a line: two of them with the same parent would need a merge """
    process = conftest.flask_db('heads')
    assert process.returncode == 0, process.stderr
    assert len(process.stdout.strip().splitlines()) == 1, process.stdout

def test_names_of_constraints(test_database):
    """ Constraints have the names that PostgreSQL gives them, which migrations use """
    engine = sqlalchemy.create_engine(test_database)
    try:
        inspector = sqlalchemy.inspect(engine)
        unique = { constraint['name'] for table in ('users', 'course_sections', 'enrollments',
            'repo_courses', 'professor_repos', 'sso_providers', 'user_identities')
            for constraint in inspector.get_unique_constraints(table) }
        assert { 'users_username_key', 'users_email_key', 'course_sections_number_key',
            'repo_courses_repo_id_name_key', 'sso_providers_alias_key' } <= unique
        assert inspector.get_pk_constraint('users')['name'] == 'users_pkey'
    finally:
        engine.dispose()

# Foreign keys to the users who changed a row of other users, which forget them when they are
# deleted, keeping the row: the professor who graded a task of a student, the head of an academic
# unit, the coordinators of a teaching team, a study plan, and an emphasis, and who wrote the letter
# to the students of a section. The students that a unit admitted to its degrees are of the unit,
# which adds them before they have an account
AUTHOR_KEYS = { 'task_grades_grader_id_fkey', 'academic_units_head_id_fkey',
    'teaching_teams_coordinator_id_fkey', 'study_plans_coordinator_id_fkey',
    'plan_emphases_coordinator_id_fkey', 'section_syllabi_author_id_fkey',
    'institution_students_user_id_fkey' }

def test_data_of_users_is_deleted_with_them(test_database):
    """ Every foreign key to users deletes its rows with the user, but the ones of the authors of
    changes of the rows of other users, of the heads of units, of the coordinators, and of the
    students of the degrees, which forget them """
    engine = sqlalchemy.create_engine(test_database)
    try:
        inspector = sqlalchemy.inspect(engine)
        keys = [(table, key) for table in inspector.get_table_names()
            for key in inspector.get_foreign_keys(table) if key['referred_table'] == 'users']
        assert keys
        for table, key in keys:
            expected = 'SET NULL' if key['name'] in AUTHOR_KEYS else 'CASCADE'
            assert key['options'].get('ondelete') == expected, (table, key['name'])
    finally:
        engine.dispose()
