""" link the single sign-on providers to institutions

Revision ID: c3f08a5d71e9
Revises: 9d2a6e4b7c58
Create Date: 2027-01-01 20:12:44.518230 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c3f08a5d71e9'
down_revision = '9d2a6e4b7c58'
branch_labels = None
depends_on = None

def find_institution() -> int | None:
    """ Return the id of the institution of the providers, the only one, or None without providers.
    Stop the migration, before it changes anything, if there is not exactly one: only a person can
    tell whose each provider is """
    connection = op.get_bind()
    aliases = connection.scalars(sa.text('SELECT alias FROM sso_providers ORDER BY alias')).all()
    if not aliases:
        return None
    ids = connection.scalars(sa.text('SELECT id FROM academic_units WHERE parent_id IS NULL')).all()
    if len(ids) != 1:
        raise RuntimeError(f'There are {len(ids)} institutions, so VygOJ cannot tell which one the'
            f' single sign-on providers belong to: {", ".join(aliases)}. With the previous version'
            ' of VygOJ, write down their settings and delete them, migrate again, and add them with'
            ' the same aliases, each one to its institution. Their users stay linked.')
    return ids[0]

def upgrade():
    """ Change the schema of the previous revision to this one. The emails of the identities are the
    ones of their users, which linked them, unless the username is another email: then nobody knows
    which one did, and their next login tells it """
    institution_id = find_institution()
    op.create_table('institution_domains',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('institution_id', sa.Integer(), nullable=False),
        sa.Column('domain', sa.String(length=120), nullable=False),
        sa.CheckConstraint("domain <> '' AND domain = lower(domain)",
            name=op.f('institution_domains_domain_check')),
        sa.ForeignKeyConstraint(['institution_id'], ['academic_units.id'],
            name=op.f('institution_domains_institution_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('institution_domains_pkey')),
        sa.UniqueConstraint('domain', name=op.f('institution_domains_domain_key')))
    op.create_index(op.f('institution_domains_institution_id_idx'), 'institution_domains',
        ['institution_id'])
    op.add_column('sso_providers', sa.Column('institution_id', sa.Integer(), nullable=True))
    op.add_column('user_identities', sa.Column('institution_id', sa.Integer(), nullable=True))
    op.add_column('user_identities', sa.Column('email', sa.String(length=128), nullable=True))
    op.add_column('user_identities', sa.Column('verified_at', sa.DateTime(timezone=True),
        nullable=True))
    if institution_id is not None:
        op.execute(sa.text('UPDATE sso_providers SET institution_id = :institution_id')
            .bindparams(institution_id=institution_id))
        op.execute('UPDATE user_identities SET institution_id = sso_providers.institution_id'
            ' FROM sso_providers WHERE sso_providers.alias = user_identities.provider')
    op.execute("UPDATE user_identities SET email = lower(coalesce(users.email, users.username))"
        " FROM users WHERE users.id = user_identities.user_id"
        " AND coalesce(users.email, users.username) LIKE '%@%'"
        " AND (users.email IS NULL OR users.username NOT LIKE '%@%'"
        " OR lower(users.email) = lower(users.username))")
    op.alter_column('sso_providers', 'institution_id', existing_type=sa.Integer(), nullable=False)
    op.create_index(op.f('sso_providers_institution_id_idx'), 'sso_providers', ['institution_id'])
    op.create_foreign_key(op.f('sso_providers_institution_id_fkey'), 'sso_providers',
        'academic_units', ['institution_id'], ['id'])
    op.create_index(op.f('user_identities_institution_id_idx'), 'user_identities',
        ['institution_id'])
    op.create_index(op.f('user_identities_email_idx'), 'user_identities', ['email'])
    op.create_foreign_key(op.f('user_identities_institution_id_fkey'), 'user_identities',
        'academic_units', ['institution_id'], ['id'], ondelete='SET NULL')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    # The indexes and the foreign keys go with the columns
    for column in ('verified_at', 'email', 'institution_id'):
        op.drop_column('user_identities', column)
    op.drop_column('sso_providers', 'institution_id')
    op.drop_table('institution_domains')
