""" store the enrollment passwords of the sections

The professor of a section sees the password that its students type to enroll (#240), so the column
keeps the password instead of its hash. Passwords cannot be recovered from their hashes, so the
sections that had one are left without password, also after a downgrade: their professors write it
again.

Revision ID: bfb7eac685c6
Revises: d1b25abeae4b
Create Date: 2026-12-24 16:01:00.763248 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'bfb7eac685c6'
down_revision = 'd1b25abeae4b'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('course_sections', sa.Column('password', sa.String(length=256), nullable=True))
    op.drop_column('course_sections', 'password_hash')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.add_column('course_sections',
        sa.Column('password_hash', sa.String(length=256), nullable=True))
    op.drop_column('course_sections', 'password')
