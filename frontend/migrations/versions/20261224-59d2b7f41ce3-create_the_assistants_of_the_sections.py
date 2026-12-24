""" create the assistants of the sections

Revision ID: 59d2b7f41ce3
Revises: e47a90c3d516
Create Date: 2026-12-24 21:26:08.274460 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '59d2b7f41ce3'
down_revision = 'e47a90c3d516'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('section_assistants',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('section_id', sa.Integer(), nullable=True),
        sa.Column('course_title', sa.String(length=256), nullable=False),
        sa.Column('number', sa.Integer(), nullable=False),
        sa.Column('place', sa.String(length=400), nullable=False),
        sa.Column('year', sa.Integer(), nullable=True),
        sa.Column('start_date', sa.Date(), nullable=True),
        sa.Column('end_date', sa.Date(), nullable=True),
        sa.Column('professor_name', sa.String(length=128), nullable=False),
        sa.Column('shown', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('section_assistants_section_id_fkey'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
            name=op.f('section_assistants_user_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('section_assistants_pkey')),
        sa.UniqueConstraint('section_id', 'user_id',
            name=op.f('section_assistants_section_id_user_id_key')))
    op.create_index(op.f('section_assistants_user_id_idx'), 'section_assistants', ['user_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f('section_assistants_user_id_idx'), table_name='section_assistants')
    op.drop_table('section_assistants')
