""" put every section in an offer

Revision ID: e4b7d29a6c15
Revises: c27d9e4a61b8
Create Date: 2026-12-31 18:05:37.402915 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'e4b7d29a6c15'
down_revision = 'c27d9e4a61b8'
branch_labels = None
depends_on = None

# The checks of the sections that nobody offers but their professor, by their names, which nothing
# needs anymore
OLD_CHECKS = {
    'course_sections_offer_check': '(offer_id IS NULL) = (offered_course_id IS NULL)',
    'course_sections_origin_check': 'course_id IS NOT NULL OR offer_id IS NOT NULL',
    'course_sections_kind_check': "kind = 'regular' OR offer_id IS NOT NULL",
}
# The condition of the sections whose students enroll by their study plans, before and after
ENROLLMENT_CHECK = 'course_sections_enrollment_check'
OLD_ENROLLMENT = "offer_id IS NULL OR kind <> 'regular' OR (NOT self_enroll AND password IS NULL)"
NEW_ENROLLMENT = "kind <> 'regular' OR (NOT self_enroll AND password IS NULL)"
# The columns that every section has now
REQUIRED_COLUMNS = ('offer_id', 'offered_course_id', 'institution_id')
COURSE_KEY = 'course_sections_course_id_fkey'

def check_sections():
    """ Stop the migration, before it changes anything, if some section is in no offer. Only a
    person can tell which unit takes it """
    sections = op.get_bind().execute(sa.text('SELECT id, course_name, year, term, campus_code,'
        ' number FROM course_sections WHERE offer_id IS NULL ORDER BY id')).all()
    if sections:
        raise RuntimeError('These sections are in no offer of an academic unit: '
            + ', '.join(f'{name} {year}-{term or "no term"}, campus {campus:02d}, section'
                f' {number:03d} (id {section_id})'
                for section_id, name, year, term, campus, number in sections)
            + '. With the previous version of VygOJ, add each one to the offer of its unit (Add to'
            ' the offer), or delete it, and migrate again.')

def upgrade():
    """ Change the schema of the previous revision to this one. The sections of an offer have the
    institution of its study plan """
    check_sections()
    op.execute('UPDATE course_sections SET institution_id = degrees.institution_id'
        ' FROM plan_offers JOIN study_plans ON study_plans.id = plan_offers.plan_id'
        ' JOIN degrees ON degrees.id = study_plans.degree_id'
        ' WHERE plan_offers.id = course_sections.offer_id'
        ' AND course_sections.institution_id IS NULL')
    for name in OLD_CHECKS:
        op.drop_constraint(name, 'course_sections', type_='check')
    op.drop_constraint(ENROLLMENT_CHECK, 'course_sections', type_='check')
    op.create_check_constraint(ENROLLMENT_CHECK, 'course_sections', NEW_ENROLLMENT)
    for column in REQUIRED_COLUMNS:
        op.alter_column('course_sections', column, existing_type=sa.Integer(), nullable=False)
    # Deleting a course does not delete the sections of the units that show it
    op.drop_constraint(op.f(COURSE_KEY), 'course_sections', type_='foreignkey')
    op.create_foreign_key(op.f(COURSE_KEY), 'course_sections', 'repo_courses', ['course_id'],
        ['id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_constraint(op.f(COURSE_KEY), 'course_sections', type_='foreignkey')
    op.create_foreign_key(op.f(COURSE_KEY), 'course_sections', 'repo_courses', ['course_id'],
        ['id'], ondelete='CASCADE')
    for column in REQUIRED_COLUMNS:
        op.alter_column('course_sections', column, existing_type=sa.Integer(), nullable=True)
    op.drop_constraint(ENROLLMENT_CHECK, 'course_sections', type_='check')
    op.create_check_constraint(ENROLLMENT_CHECK, 'course_sections', OLD_ENROLLMENT)
    for name, condition in OLD_CHECKS.items():
        op.create_check_constraint(name, 'course_sections', condition)
