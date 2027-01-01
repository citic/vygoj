""" add the curriculum guid of the institutions

Revision ID: 2f7ca04b8d63
Revises: 1e6b9f3a7c52
Create Date: 2027-01-01 14:20:37.518264 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '2f7ca04b8d63'
down_revision = '1e6b9f3a7c52'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('academic_units', sa.Column('curriculum_guid', sa.String(length=32),
        nullable=True))

def downgrade():
    """ Change the schema of this revision to the previous one """
    op.drop_column('academic_units', 'curriculum_guid')
