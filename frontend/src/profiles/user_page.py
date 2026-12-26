""" The page of a user (/user/<id>), which each logged user sees as profiles/user_access.py allows:
the photo, the name, the courses that a professor teaches, and the sections and the activity
(profiles/user_activity.py) of a student for their professors. See "Page of a user" in
design/readme.adoc """
import flask

from activity_log import log_event
from courses.course_controller import CourseController
from courses.course_section import Enrollment
from profiles.user_access import UserAccess
from profiles.user_activity import activities
from resumes.course_records import CourseRecord, courses_taught, newest_first
from resumes.resume_view import course_urls, record_view, taught_views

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
    records = [CourseRecord(section, CourseController.load_course(section.course, section))
        for section in newest_first(sections)]
    urls = course_urls(records)
    return [(record.section, { **record_view(record),
        'url': flask.url_for('get_section_student', section_id=record.section.id, user_id=user.id)
            if record.section.id in taught else urls.get(record.section.id) })
        for record in records]
