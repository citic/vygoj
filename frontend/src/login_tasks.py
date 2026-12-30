""" What VygOJ does for a user who has just logged in, with a password or with single sign-on, from
what others prepared for their email before: the invitations of their professors to sections, and
the degrees where an academic unit admitted them """
from courses.section_invitation import accept_invitations
from students.institution_student import link_students
from users import User

def after_login(user: User, sso_email: str = None) -> None:
    """ Enroll the user in the sections where they are invited, and link them to the students of
    the degrees with their email. sso_email is the one that their single sign-on provider
    verified, which may be newer than the one of the account """
    accept_invitations(user, sso_email)
    link_students(user, sso_email)
