""" The instructors of a course in its header (templates/course_header.html): the authors that its
catalog lists, by their full names or emails. An email shows the name of its account """
import dataclasses

import vyg

from admin import with_role
from db import db
from users import User

# Most instructors that the header shows, the ones that course.schema.json accepts
MAX_INSTRUCTORS = 32

@dataclasses.dataclass(frozen=True)
class Instructor:
    """ An instructor: the text of the catalog that identifies them, and the name to show """
    author: str
    name: str

def course_instructors(course: vyg.Course) -> list:
    """ Return the instructors of the course, as Instructor, in the order of its catalog, which is
    written by hand, so values that are not texts are ignored. An email without an account of a
    professor is shown as it is. A global of the templates """
    authors = course.authors if isinstance(course.authors, list) else []
    authors = [author for author in authors if isinstance(author, str) and author.strip()
        and author.isprintable()][:MAX_INSTRUCTORS]
    names = professor_names({ author.lower() for author in authors if '@' in author })
    return [Instructor(author, names.get(author.lower(), author)) for author in authors]

def professor_names(emails: set) -> dict:
    """ Return the full names of the professors with the emails, in lowercase, as {email: name}.
    The usernames are often emails too, but the email of an account goes first. Only professors,
    so a catalog cannot tell the names of the students """
    if not emails:
        return {}
    username, email = db.func.lower(User.username), db.func.lower(User.email)
    rows = db.session.execute(db.select(username, email, User.fullname)
        .where(with_role('professor'), db.or_(username.in_(emails), email.in_(emails)))).all()
    return { row[0]: row[2] for row in rows } | { row[1]: row[2] for row in rows if row[1] }
