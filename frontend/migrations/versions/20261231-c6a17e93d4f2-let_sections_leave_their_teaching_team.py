""" let sections leave their teaching team

Revision ID: c6a17e93d4f2
Revises: b81f4d6c0e93
Create Date: 2026-12-31 20:45:12.604118 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c6a17e93d4f2'
down_revision = 'b81f4d6c0e93'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. All the sections stay in the team
    of their course """
    op.add_column('course_sections', sa.Column('in_team', sa.Boolean(),
        server_default=sa.true(), nullable=False))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('course_sections', 'in_team')
