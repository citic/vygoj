""" add the requisites and corequisites of the courses of the study plans

Revision ID: e7a2f90b6d38
Revises: c5e08d17b9a4
Create Date: 2026-12-27 02:31:08.274115 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'e7a2f90b6d38'
down_revision = 'c5e08d17b9a4'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    for name in ('requisites', 'corequisites'):
        op.add_column('plan_courses', sa.Column(name, sa.String(length=300), server_default='',
            nullable=False))
        op.alter_column('plan_courses', name, server_default=None)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('plan_courses', 'corequisites')
    op.drop_column('plan_courses', 'requisites')
