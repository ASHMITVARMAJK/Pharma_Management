"""dispatch pick verification by scanning batch labels

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-14 22:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('dispatch_items') as b:
        b.add_column(sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('verified_by', sa.Integer(), nullable=True))
        b.create_foreign_key('fk_dispatch_items_verified_by', 'users', ['verified_by'], ['id'])


def downgrade() -> None:
    with op.batch_alter_table('dispatch_items') as b:
        b.drop_constraint('fk_dispatch_items_verified_by', type_='foreignkey')
        b.drop_column('verified_by')
        b.drop_column('verified_at')
