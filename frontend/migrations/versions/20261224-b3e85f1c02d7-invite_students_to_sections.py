""" invite students to sections

The professor of a section adds its students by their emails (#93). The ones without an account get
an invitation, which becomes an enrollment when they log in for the first time, and both keep the
type of enrollment of the class list, e.g. Inclusión.

Revision ID: b3e85f1c02d7
Revises: 6c0b9e4d71fa
Create Date: 2026-12-24 23:18:40.106253 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'b3e85f1c02d7'
down_revision = '6c0b9e4d71fa'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('enrollments', sa.Column('enrollment_type', sa.String(length=64),
        server_default='', nullable=False))
    op.create_table('section_invitations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('email', sa.String(length=128), nullable=False),
        sa.Column('fullname', sa.String(length=128), nullable=False),
        sa.Column('enrollment_type', sa.String(length=64), nullable=False),
        sa.Column('invited_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('section_invitations_section_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('section_invitations_pkey')),
        sa.UniqueConstraint('section_id', 'email',
            name=op.f('section_invitations_section_id_email_key')),
    )
    op.create_index(op.f('section_invitations_email_idx'), 'section_invitations', ['email'],
        unique=False)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_index(op.f('section_invitations_email_idx'), table_name='section_invitations')
    op.drop_table('section_invitations')
    op.drop_column('enrollments', 'enrollment_type')
