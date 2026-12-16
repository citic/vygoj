""" add the trust of the sessions

Whether the user trusts the computer of each session: a trusted session lasts TRUSTED_SESSION_DAYS
without use, and the others SESSION_IDLE_MINUTES without activity. The sessions of before are not
trusted.

Revision ID: d7a2482ed01a
Revises: 3fcf25939eba
Create Date: 2026-12-15 22:36:54.517017 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'd7a2482ed01a'
down_revision = '3fcf25939eba'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    # The rows of before take false, and the model sets it in the new ones
    op.add_column('user_sessions', sa.Column('trusted', sa.Boolean(), nullable=False,
        server_default=sa.false()))
    op.alter_column('user_sessions', 'trusted', server_default=None)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('user_sessions', 'trusted')
