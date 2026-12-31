""" add the requests of institutions

Revision ID: c27d9e4a61b8
Revises: 5f1b8c3d7e26
Create Date: 2026-12-31 15:20:41.118236 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c27d9e4a61b8'
down_revision = '5f1b8c3d7e26'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('institution_requests',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('requester_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('acronym', sa.String(length=16)),
        sa.Column('institution_type', sa.String(length=16), nullable=False),
        sa.Column('website', sa.String(length=200)),
        sa.Column('message', sa.String(length=500), nullable=False),
        sa.Column('reject_reason', sa.String(length=500)),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['requester_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('requester_id'))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The requests
    are lost """
    op.drop_table('institution_requests')
