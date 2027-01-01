""" What VygOJ does for a user who has just logged in, with a password or with single sign-on, from
what others prepared for their email before: the invitations of their professors to sections, and
the degrees where an academic unit admitted them """
from courses.section_invitation import accept_invitations
from email_proof import own_emails
from students.institution_student import link_students
from users import User

def after_login(user: User) -> None:
    """ Enroll the user in the sections where they are invited, and link them to the students of
    the degrees with their emails. The ones of an institution with single sign-on are theirs only
    after logging in with it (email_proof.py) """
    emails = own_emails(user)
    accept_invitations(user, emails)
    link_students(user, emails)
