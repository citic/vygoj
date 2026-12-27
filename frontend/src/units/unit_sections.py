""" The sections that an academic unit offers (/admin/units/<id>/sections), for administrators and
who heads it or a unit that contains it, who may delete or archive them, e.g. because their
professor left (courses/section_removal.py). They see how many students each one has, never who they
are nor their grades. See "Closing a section" in design/readme.adoc """
import flask
from flask_babel import gettext, lazy_gettext

from courses.course_section import CourseSection
from courses.repo_course import RepoCourse
from courses.section_unit import SectionUnit
from data_table import Column, DataTable, text_match
from db import db
from repos.professor_repo import ProfessorRepo
from units.unit_access import UnitAccess
from units.unit_controller import UnitController
from users import User

# The number of the section with 3 digits, and its period, as the pages show them
NUMBER = db.func.lpad(db.cast(CourseSection.number, db.String), 3, '0')
PERIOD = db.func.concat_ws('-', db.func.nullif(CourseSection.year, 0),
    db.func.nullif(CourseSection.term, ''))
SECTION_COLUMNS = [
    # Not shown: the last sections offered go first
    Column('id', '#', CourseSection.id),
    Column('course', lazy_gettext('Course'), RepoCourse.name, text_match(RepoCourse.name)),
    Column('number', lazy_gettext('Section'), CourseSection.number, text_match(NUMBER)),
    Column('period', lazy_gettext('Period'), PERIOD, text_match(PERIOD)),
    Column('professor', lazy_gettext('Professor'), User.fullname, text_match(User.fullname)),
    Column('start', lazy_gettext('Start date'), CourseSection.start_date),
    Column('end', lazy_gettext('End date'), CourseSection.end_date),
    Column('archive', lazy_gettext('Archive date'), CourseSection.archive_date),
]

class UnitSectionController:
    """ Shows the sections of a unit """

    @staticmethod
    def show(unit_id: int):
        """ Show the sections of the unit of the given id, or all the ones of an institution, the
        last ones offered first """
        access = UnitAccess()
        unit = UnitController.find_unit(unit_id)
        access.require(access.may_add(unit))
        offered = (CourseSection.institution_id == unit.id if unit.parent_id is None
            else CourseSection.id.in_(db.select(SectionUnit.section_id)
                .where(SectionUnit.unit_id == unit.id)))
        sections = DataTable(db.select(CourseSection)
            .join(RepoCourse, RepoCourse.id == CourseSection.course_id)
            .join(ProfessorRepo, ProfessorRepo.id == RepoCourse.repo_id)
            .join(User, User.id == ProfessorRepo.user_id).where(offered), SECTION_COLUMNS,
            'get_unit_sections', '-id', unit_id=unit.id)
        professor_ids = { section.course.repo.user_id for section in sections.rows }
        return flask.render_template('unit_sections.html', it={
            'title': gettext('Sections of %(unit)s', unit=unit.full_name()),
            'user': flask.session.get('user'),
            'unit': unit,
            'sections': sections,
            'students': CourseSection.student_counts(sections.rows),
            'professors': { user.id: user for user in db.session.scalars(
                db.select(User).where(User.id.in_(professor_ids))) },
            'breadcrumbs': [UnitController.institutions_link(),
                UnitController.institution_link(unit.institution())],
        })
