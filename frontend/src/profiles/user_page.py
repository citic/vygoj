""" The page of a user (/user/<id>), which each logged user sees as profiles/user_access.py allows:
the photo, the name, the courses that a professor teaches, and the sections and the activity
(profiles/user_activity.py) of a student for their professors. The students also see the charts of
their progress (profiles/progress_charts.py). See "Page of a user" in design/readme.adoc """
import flask

from activity_log import log_event
from courses.course_controller import CourseController
from courses.course_section import Enrollment, section_code
from courses.material_points import weights_of
from profiles.progress_charts import SectionGrades, progress_charts
from profiles.user_access import UserAccess
from profiles.user_activity import MAX_SECTIONS, activities
from resumes.course_records import courses_taught, section_records
from resumes.resume_view import course_urls, record_view, taught_views
from users import Progress

class UserPageController:
    """ Shows the page of a user """

    @staticmethod
    def show(user_id: int):
        """ Show the page of the user of the given id to the logged user, or 403 if they may not see
        anything of them """
        access = UserAccess.find(user_id)
        user = access.user
        # Who looked at the data of whom
        log_event('visit', { 'page_user_id': user.id })
        sections = section_views(access)
        return flask.render_template('user_page.html', it={
            'title': user.fullname or user.username,
            'user': flask.session.get('user'),
            'shown_user': user,
            'access': access,
            'sections': [view for _, view in sections],
            'courses_taught': taught_views(courses_taught(user.id)),
            'activities': activities(access, sections),
            'progress': own_progress(user.id, sections) if access.is_own else [],
        })

def section_views(access: UserAccess) -> list:
    """ Return the sections where the user is or was enrolled that the logged user may see, the
    newest first, as [(section, view)], with the view as record_view(), with a URL if they may open
    it: the page of the student in the section for its professor, or the one of the course for the
    user and the administrators, who see every section """
    user = access.user
    taught = { section.id for section in access.shared_sections }
    sections = (Enrollment.sections_of(user.id) if access.sees_everything()
        else access.shared_sections)
    records = section_records(sections)
    urls = course_urls(records)
    return [(record.section, { **record_view(record),
        'url': flask.url_for('get_section_student', section_id=record.section.id, user_id=user.id)
            if record.section.id in taught else urls.get(record.section.id) })
        for record in records]

def own_progress(user_id: int, sections: list) -> list:
    """ Return the charts of the progress of the logged user, of the given id, in the last sections
    where they are or were enrolled and that started, as [(record_view(), ProgressCharts)], from
    the sections of section_views(), without the ones that have nothing to show yet. Nobody else
    gets them here, not even administrators, since they tell the grades: the professors have the
    ones of their sections in the page of the student there """
    found = []
    started = [(section, view) for section, view in sections if section.has_started()]
    for section, view in started[:MAX_SECTIONS]:
        course, code = view['course'], section_code(section)
        if course is None:
            continue
        grades = Progress.of_users(course.name, code, [user_id]).get(user_id, {})
        concepts, tasks, _ = CourseController.grade_of(course, section, code, grades, user_id)
        charts = progress_charts(section, user_id, SectionGrades(section, concepts, tasks, grades,
            weights_of(CourseController.material_values(course))))
        if any(charts):
            found.append((view, charts))
    return found
