""" The form of the dates of the assessment tasks of a section (courses/task_dates.py), in the
Others tab of its page, with a row for each task of its assessment """
import datetime

from flask_babel import gettext

from courses.course_section import MAX_YEAR, MIN_YEAR, CourseSection
from courses.section_breakdown import section_scheme
from courses.section_calendar import in_time_zone
from courses.section_progress import task_contents
from courses.student_tasks import added_components
from courses.task_dates import TaskDates, TaskTimes

# The fields of a task, and the format of their values, the one of <input type="datetime-local">
FIELDS = TaskTimes._fields
FIELD_FORMAT = '%Y-%m-%dT%H:%M'

class TaskDatesForm:
    """ The dates of the tasks of a section: a row for each component and task of its assessment, as
    the table of their scores (task_contents()), and the texts of the fields of each task, named
    start-<task> and deadline-<task>, where <task> is e.g. 12.3, the task 3 of the component 12 """

    def __init__(self, section: CourseSection, sent: dict = None):
        """ Take the section, and the fields that the professor sent, if they did. A task without
        its fields, e.g. one added meanwhile in another tab, keeps its dates """
        self.rows = task_contents(added_components(section_scheme(section)),
            has_catalog=section.course is not None)
        stored = TaskDates.of_section(section.id)
        # The fields of each task, {name: {field: text}}, the dates that they have, {(component id,
        # task number): TaskTimes}, and the errors of the tasks, {name: text}
        self.texts, self.dates, self.errors = {}, {}, {}
        for row in self.rows:
            if row['type'] != 'task':
                continue
            name = row['name']
            component_id, number = map(int, name.split('.'))
            times = stored.get((component_id, number), TaskTimes())
            self.texts[name] = { field: moment.strftime(FIELD_FORMAT) if moment else ''
                for field, moment in times._asdict().items() }
            if sent is not None and all(f'{field}-{name}' in sent for field in FIELDS):
                self.read(name, (component_id, number), sent)

    def read(self, name: str, key: tuple, sent: dict):
        """ Take the fields of a task, and check them """
        self.texts[name] = { field: sent[f'{field}-{name}'] for field in FIELDS }
        try:
            times = TaskTimes(*map(parse_moment, self.texts[name].values()))
        except ValueError:
            self.errors[name] = gettext('Write whole dates and times, in years from %(first)s to'
                ' %(last)s.', first=MIN_YEAR, last=MAX_YEAR)
            return
        if all(times) and times.start >= times.deadline:
            self.errors[name] = gettext('The task must end after it starts.')
        self.dates[key] = times

def parse_moment(text: str) -> datetime.datetime | None:
    """ Return the date and time of a field in the time zone of the sections, or None if it is
    empty. Raise ValueError if it is not valid """
    if not text:
        return None
    moment = datetime.datetime.strptime(text, FIELD_FORMAT)
    if not MIN_YEAR <= moment.year <= MAX_YEAR:
        raise ValueError('the year is out of range')
    return in_time_zone(moment)
