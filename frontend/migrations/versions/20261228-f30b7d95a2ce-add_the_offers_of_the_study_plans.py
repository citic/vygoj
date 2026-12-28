""" add the offers of the study plans

Revision ID: f30b7d95a2ce
Revises: 6a1f8e2c4d97
Create Date: 2026-12-28 09:40:17.665204 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'f30b7d95a2ce'
down_revision = '6a1f8e2c4d97'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.create_table('plan_offers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plan_id', sa.Integer(), nullable=False),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('term', sa.String(length=3), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=True),
        sa.Column('duration', sa.String(length=16), nullable=False),
        sa.Column('weeks', sa.Integer(), nullable=True),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('weeks BETWEEN 1 AND 60', name='plan_offers_weeks_check'),
        sa.ForeignKeyConstraint(['plan_id'], ['study_plans.id'],
            name=op.f('plan_offers_plan_id_fkey')),
        sa.PrimaryKeyConstraint('id', name=op.f('plan_offers_pkey')),
        sa.UniqueConstraint('plan_id', 'year', 'term', name='plan_offers_term_key'))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_table('plan_offers')
