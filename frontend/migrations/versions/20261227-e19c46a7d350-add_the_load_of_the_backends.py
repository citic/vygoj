""" add the load of the backends

Revision ID: e19c46a7d350
Revises: b83f5d20c6e1
Create Date: 2026-12-27 18:10:45.920167 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'e19c46a7d350'
down_revision = 'b83f5d20c6e1'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('backend_samples', sa.Column('cpu_busy', sa.Float(), nullable=True))
    op.add_column('backend_samples', sa.Column('cpu_total', sa.Float(), nullable=True))
    op.add_column('backend_samples', sa.Column('cpu', sa.Float(), nullable=True))
    op.add_column('backend_samples', sa.Column('memory_used', sa.BigInteger(), nullable=True))
    op.add_column('backend_samples', sa.Column('memory_total', sa.BigInteger(), nullable=True))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    for name in ('memory_total', 'memory_used', 'cpu', 'cpu_total', 'cpu_busy'):
        op.drop_column('backend_samples', name)
