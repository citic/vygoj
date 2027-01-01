""" Whose the emails are. What others prepare for an email, the invitations of the professors to
their sections and the students that the units admit to their degrees, is for the account of its
owner. An email of a domain of an institution with single sign-on is only of the account that logged
in with it and proved it (UserIdentity), never of the one that just has it written, e.g. by a
mistake in a file of users. The other emails, which no provider proves, are of the account that has
them. See "Owners of the emails" in design/readme.adoc """
from db import db
from sso_provider import SsoProvider, UserIdentity
from units.academic_unit import InstitutionDomain
from units.institution_domain import email_domain
from users import User

def sso_emails(emails) -> set:
    """ Return the ones among the emails, in lowercase, that only single sign-on proves: the ones of
    the domains of the institutions with an active provider """
    domains = { email_domain(email) for email in emails } - { '' }
    if not domains:
        return set()
    found = set(db.session.scalars(db.select(InstitutionDomain.domain)
        .join(SsoProvider, SsoProvider.institution_id == InstitutionDomain.institution_id)
        .where(InstitutionDomain.domain.in_(domains), SsoProvider.status == 'active')))
    return { email for email in emails if email_domain(email) in found }

def own_emails(user: User) -> set:
    """ Return the emails of the user, in lowercase: the ones that a provider proved, and the email
    and username of their account, which is often their email, unless only single sign-on proves
    them """
    written = { value.lower() for value in (user.email, user.username) if value }
    proved = set(db.session.scalars(db.select(UserIdentity.email)
        .where(UserIdentity.user_id == user.id, UserIdentity.email.is_not(None))))
    return written - sso_emails(written) | proved

def find_owners(emails) -> dict:
    """ Return the accounts of the emails, in lowercase, as {email: row}, with the id and status of
    each User, without the emails that are of nobody yet. The account that proved an email goes
    first, then the one that has it as email, and then as username """
    emails = set(emails)
    written = emails - sso_emails(emails)
    username, email = db.func.lower(User.username), db.func.lower(User.email)
    owners = {}
    # Each query replaces the accounts of the ones before it
    for column, wanted in ((username, written), (email, written), (UserIdentity.email, emails)):
        query = db.select(User.id, User.status, column.label('owned')).where(column.in_(wanted))
        if column is UserIdentity.email:
            query = query.join(UserIdentity, UserIdentity.user_id == User.id)
        owners.update({ row.owned: row for row in db.session.execute(query) })
    return owners
