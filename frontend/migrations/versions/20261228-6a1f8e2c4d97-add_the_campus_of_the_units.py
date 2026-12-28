""" add the campus of the academic units

Revision ID: 6a1f8e2c4d97
Revises: e19c46a7d350
Create Date: 2026-12-28 09:12:44.301877 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '6a1f8e2c4d97'
down_revision = 'e19c46a7d350'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('academic_units',
        sa.Column('campus', sa.String(length=64), server_default='', nullable=False))
    op.add_column('academic_units',
        sa.Column('campus_code', sa.Integer(), server_default='0', nullable=False))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('academic_units', 'campus_code')
    op.drop_column('academic_units', 'campus')
