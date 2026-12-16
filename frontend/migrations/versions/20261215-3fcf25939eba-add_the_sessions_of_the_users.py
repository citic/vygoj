""" add the sessions of the users

A row per login of a user in a browser, whose guid the session cookie keeps, so users see their
sessions in their preferences and end the ones of other browsers. The sessions of the cookies of
before have no row, so they end at their next request, and their users log in again.

Revision ID: 3fcf25939eba
Revises: 034b668c9279
Create Date: 2026-12-15 22:18:32.366957 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '3fcf25939eba'
down_revision = '034b668c9279'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('user_sessions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('session_guid', sa.String(length=32), nullable=False),
        sa.Column('created', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_active', sa.DateTime(timezone=True), nullable=False),
        sa.Column('address', sa.String(length=64), nullable=False),
        sa.Column('user_agent', sa.String(length=256), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('user_sessions_user_id_fkey'),
            ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('user_sessions_pkey')),
        sa.UniqueConstraint('session_guid', name=op.f('user_sessions_session_guid_key')))
    op.create_index(op.f('user_sessions_user_id_idx'), 'user_sessions', ['user_id'], unique=False)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f('user_sessions_user_id_idx'), table_name='user_sessions')
    op.drop_table('user_sessions')
