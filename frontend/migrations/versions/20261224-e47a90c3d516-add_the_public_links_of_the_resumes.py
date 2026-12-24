""" add the public links of the résumés

Revision ID: e47a90c3d516
Revises: c81e5f0a72bd
Create Date: 2026-12-24 20:14:37.905118 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'e47a90c3d516'
down_revision = 'c81e5f0a72bd'
branch_labels = None
depends_on = None

# The new columns that are never null, with the value of the résumés of before
COLUMNS = { 'shows_avatar': sa.true(), 'shows_contact': sa.false(), 'shows_record': sa.false(),
    'hidden': sa.false() }

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('resumes', sa.Column('public_guid', sa.String(length=32), nullable=True))
    op.create_unique_constraint(op.f('resumes_public_guid_key'), 'resumes', ['public_guid'])
    for name, value in COLUMNS.items():
        op.add_column('resumes', sa.Column(name, sa.Boolean(), nullable=False,
            server_default=value))
        # The model sets it in the new ones
        op.alter_column('resumes', name, server_default=None)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    for name in reversed(COLUMNS):
        op.drop_column('resumes', name)
    op.drop_constraint(op.f('resumes_public_guid_key'), 'resumes', type_='unique')
    op.drop_column('resumes', 'public_guid')
