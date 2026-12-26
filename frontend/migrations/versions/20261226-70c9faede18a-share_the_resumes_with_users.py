""" share the résumés with users

Revision ID: 70c9faede18a
Revises: 4a8c1e6fd290
Create Date: 2026-12-26 09:12:44.310275 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '70c9faede18a'
down_revision = '4a8c1e6fd290'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. The résumés of before are shared
    with no user until their owners choose it """
    op.add_column('resumes', sa.Column('shared_roles', sa.ARRAY(sa.String(length=16)),
        nullable=False, server_default='{}'))
    # The model sets it in the new ones
    op.alter_column('resumes', 'shared_roles', server_default=None)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('resumes', 'shared_roles')
