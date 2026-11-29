""" ${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date} """
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}
# Revision identifiers, used by Alembic to apply the migrations in order
revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}

def upgrade():
    """ Change the schema of the previous revision to this one """
    ${upgrades if upgrades else "pass"}

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    ${downgrades if downgrades else "pass"}
