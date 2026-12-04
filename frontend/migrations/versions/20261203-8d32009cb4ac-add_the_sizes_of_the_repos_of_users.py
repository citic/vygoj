""" add the sizes of the repos of users

The users page of administrators shows the disk that each user takes: the bytes of their student
repo, measured after each run, and of each of their professor repos with its snapshots, measured
after each clone or pull and when a snapshot is added or removed. Both are empty (NULL) until
their first measure, so the existing users and repos show none until then.

Revision ID: 8d32009cb4ac
Revises: 1901b1ce4b7c
Create Date: 2026-12-03 17:34:40.150855 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '8d32009cb4ac'
down_revision = '1901b1ce4b7c'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('users', sa.Column('student_repo_size', sa.BigInteger(), nullable=True))
    op.add_column('professor_repos', sa.Column('repo_size', sa.BigInteger(), nullable=True))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_column('professor_repos', 'repo_size')
    op.drop_column('users', 'student_repo_size')
