""" The instructors of a course in its header (templates/course_header.html) and in its card in the
home page (course_entry() of templates/macros.html): the authors that its catalog lists, by their
full names or emails. The email of a professor shows their name, with a link to their page
(profiles/user_page.py) """
import dataclasses

import flask

import vyg

from admin import with_role
from db import db
from users import User

# Most instructors that a course shows, the ones that course.schema.json accepts
MAX_INSTRUCTORS = 32

@dataclasses.dataclass(frozen=True)
class Instructor:
    """ An instructor: the name to show, and the id of their user, or None without a page """
    name: str
    user_id: int | None = None

def course_instructors(course: vyg.Course, sections: list = ()) -> list:
    """ Return the instructors of the course, as Instructor, in the order of its catalog. A text
    that is not the email of a professor is shown as it is. A course without a repo has no catalog:
    its instructors are the professors of the given sections that show it. A global of the
    templates """
    if not course.repo:
        users = dict.fromkeys(user for section in sections for user in section.professors
            if user.has_public_name())
        return [Instructor(user.fullname or user.username,
            user.id if user.has_professor_page() else None) for user in users][:MAX_INSTRUCTORS]
    authors = course_authors(course)
    professors = find_professors(author_emails(authors))
    return [professors.get(author.lower()) or Instructor(author) for author in authors]

def load_instructors(courses: list):
    """ Find the professors of all the courses at once, before a page shows the instructors of each
    one, so it does not ask the database for the ones of each course """
    find_professors({ email for course in courses
        for email in author_emails(course_authors(course)) })

def course_authors(course: vyg.Course) -> list:
    """ Return the authors of the catalog of the course, which is written by hand, so values that
    are not texts are ignored """
    authors = course.authors if isinstance(course.authors, list) else []
    return [author for author in authors if isinstance(author, str) and author.strip()
        and author.isprintable()][:MAX_INSTRUCTORS]

def author_emails(authors: list) -> set:
    """ Return the emails among the authors, in lowercase """
    return { author.lower() for author in authors if '@' in author }

def find_professors(emails: set) -> dict:
    """ Return the professors of the emails, in lowercase, as {email: Instructor}, with None for the
    emails that no professor has. The usernames are often emails too, but the email of an account
    goes first. Only professors, so a catalog cannot tell the names of the students, and only the
    active ones have a page that everybody opens (profiles/user_access.py). They are kept during
    the request """
    found = flask.g.setdefault('professors', {})
    missing = emails - found.keys()
    if missing:
        username, email = db.func.lower(User.username), db.func.lower(User.email)
        rows = db.session.execute(db.select(username, email, User.fullname, User.id, User.status)
            .where(with_role('professor'), db.or_(username.in_(missing),
                email.in_(missing)))).all()
        professors = [(username, email, Instructor(fullname or username,
            user_id if status == 'active' else None))
            for username, email, fullname, user_id, status in rows]
        found.update(dict.fromkeys(missing))
        found.update({ name: professor for name, _, professor in professors if name in missing })
        found.update({ email: professor for _, email, professor in professors if email in missing })
    return found
