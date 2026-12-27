""" add the samples of the backends

Revision ID: b83f5d20c6e1
Revises: d4b7a1c95e20
Create Date: 2026-12-27 17:05:12.407315 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'b83f5d20c6e1'
down_revision = 'd4b7a1c95e20'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('backend_samples',
        sa.Column('taken', sa.DateTime(timezone=True), nullable=False),
        sa.Column('uri', sa.Text(), nullable=False),
        sa.Column('online', sa.Boolean(), nullable=False),
        sa.Column('version', sa.String(length=64), nullable=False),
        sa.Column('commit', sa.String(length=64), nullable=False),
        sa.Column('jobs', sa.Integer(), nullable=False),
        sa.Column('slots', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('taken', 'uri', name=op.f('backend_samples_pkey')))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('backend_samples')
