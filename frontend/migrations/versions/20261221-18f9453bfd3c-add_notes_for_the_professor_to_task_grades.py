""" add notes for the professor to task grades

The grades of the tasks get notes for the professor, as the assessments of concepts, which the
student never reads (#229). The grades before have none.

Revision ID: 18f9453bfd3c
Revises: afbf16da3306
Create Date: 2026-12-21 10:47:47.986977 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '18f9453bfd3c'
down_revision = 'afbf16da3306'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('task_grades', sa.Column('professor_notes', sa.String(length=4000),
        server_default='', nullable=False))
    # The model sets the notes of each new grade
    op.alter_column('task_grades', 'professor_notes', server_default=None)

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('task_grades', 'professor_notes')
