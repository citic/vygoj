""" When the assessment tasks of a section start and end (#262), e.g. an exam or the delivery of a
project, which its professors write in the Others tab of its page (courses/task_dates_form.py). The
students read them in the letter of the section (syllabi/syllabus_schedule.py) and beside their
grades (courses/student_tasks.py). They only inform: a late task keeps its grade. The sections of a
team share the components of their assessment, so the dates are of each section. See "Dates of the
tasks" in design/readme.adoc """
import datetime
import typing

from courses.assessment_scheme import MAX_TASKS
from courses.material_dates import moment_text
from courses.section_calendar import time_zone
from db import db

class TaskTimes(typing.NamedTuple):
    """ When a task starts and ends, in the time zone of the sections, None if it is not told """
    start: datetime.datetime | None = None
    deadline: datetime.datetime | None = None

    def iso(self) -> list:
        """ Return both in ISO 8601, for the log """
        return [moment and moment.isoformat() for moment in self]

    def view(self) -> dict:
        """ Return both for the pages, as {text, iso}, or None """
        return { name: moment and { 'text': moment_text(moment), 'iso': moment.isoformat() }
            for name, moment in self._asdict().items() }

class TaskDates(db.Model):
    """ The dates of a task of a component of the assessment of a section """
    __tablename__ = 'task_dates'
    __table_args__ = (
        db.CheckConstraint(f'task_number BETWEEN 1 AND {MAX_TASKS}',
            name='task_dates_task_number_check'),
        db.CheckConstraint('start IS NOT NULL OR deadline IS NOT NULL',
            name='task_dates_dates_check'),
        db.CheckConstraint('start < deadline', name='task_dates_order_check'))
    # Deleting the section or the component deletes its dates
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        primary_key=True)
    component_id = db.Column(db.Integer, db.ForeignKey('assessment_components.id',
        ondelete='CASCADE'), primary_key=True, index=True)
    # The task of the component, from 1. One that the component does not have anymore keeps its
    # dates, in case that it has more tasks again
    task_number = db.Column(db.SmallInteger, primary_key=True)
    start = db.Column(db.DateTime(timezone=True))
    # The last minute of the task, as the professor types it
    deadline = db.Column(db.DateTime(timezone=True))

    @staticmethod
    def of_section(section_id: int | None) -> dict:
        """ Return the dates of the tasks of the section of the given id, none without it, as
        {(component id, task number): TaskTimes} """
        if section_id is None:
            return {}
        zone = time_zone()
        return { (row.component_id, row.task_number): TaskTimes(*(moment and moment.astimezone(zone)
            for moment in (row.start, row.deadline)))
            for row in db.session.scalars(db.select(TaskDates).filter_by(section_id=section_id)) }

    @staticmethod
    def store(section_id: int, dates: dict):
        """ Set the dates of the given tasks in the section (of_section()), in the transaction of
        the request, which locked the section """
        for (component_id, number), times in dates.items():
            key = { 'section_id': section_id, 'component_id': component_id, 'task_number': number }
            db.session.execute(db.delete(TaskDates).filter_by(**key))
            if any(times):
                db.session.add(TaskDates(**key, **times._asdict()))

    @staticmethod
    def move(section_id: int, component_ids: dict):
        """ Give the dates of the tasks of the section to the components that take the place of
        theirs, {id: id of the other one}, when it has another assessment """
        if not component_ids:
            return
        of_section = TaskDates.section_id == section_id
        db.session.execute(db.delete(TaskDates).where(of_section,
            TaskDates.component_id.in_(component_ids.values())))
        db.session.execute(db.update(TaskDates).where(of_section,
            TaskDates.component_id.in_(component_ids.keys()))
            .values(component_id=db.case(component_ids, value=TaskDates.component_id)),
            execution_options={ 'synchronize_session': False })
