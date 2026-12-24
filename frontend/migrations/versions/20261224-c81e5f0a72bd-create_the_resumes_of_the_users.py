""" create the résumés of the users

Revision ID: c81e5f0a72bd
Revises: a3f1c27d9e58
Create Date: 2026-12-24 19:02:11.536904 """
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c81e5f0a72bd'
down_revision = 'a3f1c27d9e58'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('resumes',
        sa.Column('user_id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('content', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('resumes_user_id_fkey'),
            ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', name=op.f('resumes_pkey')))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('resumes')
