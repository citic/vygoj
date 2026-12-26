""" The Profile tab of the page of a student of a section for its professor
(courses/section_student.py), with what the page of the student (profiles/user_page.py) tells to
their professors, so they do not leave the section to see it: the email, the résumé if the student
shares it, the activity in the section beside its median, and the other sections that the student
takes or took with the professor. See "Page of a user" in design/readme.adoc """
import flask

from courses.course_section import CourseSection, section_code
from profiles.user_access import UserAccess
from profiles.user_activity import user_activity
from resumes.course_records import section_records
from resumes.resume_view import record_view
from users import User

def student_profile(section: CourseSection, student: User) -> dict:
    """ Return the data of the tab for the student of the section, whose professor is the logged
    user: who sees what (UserAccess), the activity of the student in the section (UserActivity),
    and the other sections, the newest first, as record_view(), with the URLs of their tabs """
    access = UserAccess.find(student.id)
    others = [other for other in access.shared_sections if other.id != section.id]
    return {
        'access': access,
        'activity': user_activity(student.id, section, shows_median=True),
        'other_sections': [{ **record_view(record), 'url': profile_url(record.section, student) }
            for record in section_records(others)],
    }

def profile_url(section: CourseSection, student: User) -> str:
    """ Return the URL of the Profile tab of the student in the section """
    return flask.url_for('get_section_student', section_id=section.id, user_id=student.id,
        _anchor='profile')

def profile_breadcrumbs(access: UserAccess, section_id: int | None) -> list | None:
    """ Return the breadcrumbs of what the logged user opened from the Profile tab of the user in
    the section of the given id, which go back to it and to the students of the section, or None if
    it is not a section of theirs where the user is enrolled, since anybody writes the id """
    section = next((shared for shared in access.shared_sections if shared.id == section_id), None)
    if section is None:
        return None
    return [
        { 'href': flask.url_for('get_index', _anchor='taught_courses'),
            'text': section.course.name },
        { 'href': flask.url_for('get_section', section_id=section.id, _anchor='students'),
            'text': section_code(section) },
        { 'href': profile_url(section, access.user), 'text': access.user.username },
    ]
