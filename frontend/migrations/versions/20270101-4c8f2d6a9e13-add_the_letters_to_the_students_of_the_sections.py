""" add the letters to the students of the sections

Revision ID: 4c8f2d6a9e13
Revises: 7b3e91d5f0c4
Create Date: 2027-01-01 21:20:37.418260 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '4c8f2d6a9e13'
down_revision = '7b3e91d5f0c4'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('section_syllabi',
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('methodology', sa.Text(), nullable=False),
        sa.Column('own_references', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('author_id', sa.Integer(), nullable=True),
        sa.Column('saved_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['author_id'], ['users.id'],
            name=op.f('section_syllabi_author_id_fkey'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['section_id'], ['course_sections.id'],
            name=op.f('section_syllabi_section_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('section_id', name=op.f('section_syllabi_pkey')))
    op.create_index(op.f('section_syllabi_author_id_idx'), 'section_syllabi', ['author_id'])

def downgrade():
    """ Change the schema of this revision to the previous one """
    op.drop_table('section_syllabi')
