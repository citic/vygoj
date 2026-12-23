""" add the calendars of the institutions

Each institution has its days without lessons: Holy Week, which was the SKIP_HOLY_WEEK setting of
the whole judge, and its breaks (vacations and holidays). No institution skips Holy Week until an
administrator says it in its page.

Revision ID: c7d05b83e916
Revises: a4c91e7d2b58
Create Date: 2026-12-23 14:05:37.902114 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c7d05b83e916'
down_revision = 'a4c91e7d2b58'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('academic_units', sa.Column('skips_holy_week', sa.Boolean(),
        server_default=sa.false(), nullable=False))
    op.alter_column('academic_units', 'skips_holy_week', server_default=None)
    op.create_check_constraint('academic_units_skips_holy_week_check', 'academic_units',
        'parent_id IS NULL OR NOT skips_holy_week')
    op.create_table('lesson_breaks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('institution_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('first_day', sa.Date(), nullable=False),
        sa.Column('last_day', sa.Date(), nullable=False),
        sa.Column('yearly', sa.Boolean(), nullable=False),
        sa.CheckConstraint("name <> ''", name='lesson_breaks_name_check'),
        sa.CheckConstraint('last_day >= first_day', name='lesson_breaks_last_day_check'),
        sa.ForeignKeyConstraint(['institution_id'], ['academic_units.id'],
            name=op.f('lesson_breaks_institution_id_fkey'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('lesson_breaks_pkey')))
    op.create_index(op.f('lesson_breaks_institution_id_idx'), 'lesson_breaks',
        ['institution_id'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('lesson_breaks')
    op.drop_constraint('academic_units_skips_holy_week_check', 'academic_units', type_='check')
    op.drop_column('academic_units', 'skips_holy_week')
