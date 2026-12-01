"""batch lineage for partial transfers (splits) and rework returned to stock

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-14 20:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

QTY = sa.Numeric(14, 3, asdecimal=False)


def upgrade() -> None:
    with op.batch_alter_table('material_batches') as b:
        b.add_column(sa.Column('parent_batch_id', sa.Integer(), nullable=True))
        b.create_foreign_key('fk_material_batches_parent', 'material_batches', ['parent_batch_id'], ['id'])
        b.create_index('ix_material_batches_parent_batch_id', ['parent_batch_id'])
    with op.batch_alter_table('manufacturing_orders') as b:
        b.add_column(sa.Column('rework_returned_qty', QTY, nullable=False, server_default='0'))
    with op.batch_alter_table('stock_transfers') as b:
        b.add_column(sa.Column('quantity', QTY, nullable=True))
        b.add_column(sa.Column('new_batch_id', sa.Integer(), nullable=True))
        b.create_foreign_key('fk_stock_transfers_new_batch', 'material_batches', ['new_batch_id'], ['id'])


def downgrade() -> None:
    with op.batch_alter_table('stock_transfers') as b:
        b.drop_constraint('fk_stock_transfers_new_batch', type_='foreignkey')
        b.drop_column('new_batch_id')
        b.drop_column('quantity')
    with op.batch_alter_table('manufacturing_orders') as b:
        b.drop_column('rework_returned_qty')
    with op.batch_alter_table('material_batches') as b:
        b.drop_index('ix_material_batches_parent_batch_id')
        b.drop_constraint('fk_material_batches_parent', type_='foreignkey')
        b.drop_column('parent_batch_id')
