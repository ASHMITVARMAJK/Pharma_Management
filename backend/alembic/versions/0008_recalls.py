"""product recalls: recalls, affected batches, customers, shipments, timeline

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-16 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None

QTY = sa.Numeric(14, 3, asdecimal=False)


def upgrade() -> None:
    op.create_table('recalls',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('recall_number', sa.String(length=30), nullable=True),
        sa.Column('title', sa.String(length=150), nullable=False),
        sa.Column('reason', sa.String(length=1000), nullable=False),
        sa.Column('classification', sa.String(length=3), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('origin_batch_id', sa.Integer(), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('authority_notified_on', sa.Date(), nullable=True),
        sa.Column('authority_reference', sa.String(length=100), nullable=True),
        sa.Column('authority_notes', sa.String(length=500), nullable=True),
        sa.Column('effectiveness_notes', sa.String(length=1000), nullable=True),
        sa.Column('closed_by', sa.Integer(), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('notes', sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(['origin_batch_id'], ['material_batches.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['closed_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('recall_number'))
    op.create_index('ix_recalls_status', 'recalls', ['status'])
    op.create_index('ix_recalls_origin_batch_id', 'recalls', ['origin_batch_id'])
    op.create_table('recall_batches',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('recall_id', sa.Integer(), nullable=False),
        sa.Column('batch_id', sa.Integer(), nullable=False),
        sa.Column('role', sa.String(length=10), nullable=False),
        sa.Column('status_before', sa.String(length=20), nullable=True),
        sa.Column('qty_at_start', QTY, nullable=False),
        sa.Column('disposition', sa.String(length=12), nullable=False),
        sa.Column('disposition_by', sa.Integer(), nullable=True),
        sa.Column('disposition_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('disposition_note', sa.String(length=300), nullable=True),
        sa.ForeignKeyConstraint(['recall_id'], ['recalls.id']),
        sa.ForeignKeyConstraint(['batch_id'], ['material_batches.id']),
        sa.ForeignKeyConstraint(['disposition_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_recall_batches_recall_id', 'recall_batches', ['recall_id'])
    op.create_index('ix_recall_batches_batch_id', 'recall_batches', ['batch_id'])
    op.create_table('recall_customers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('recall_id', sa.Integer(), nullable=False),
        sa.Column('customer_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=14), nullable=False),
        sa.Column('notify_method', sa.String(length=15), nullable=True),
        sa.Column('notified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('notified_by', sa.Integer(), nullable=True),
        sa.Column('notify_note', sa.String(length=300), nullable=True),
        sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['recall_id'], ['recalls.id']),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id']),
        sa.ForeignKeyConstraint(['notified_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_recall_customers_recall_id', 'recall_customers', ['recall_id'])
    op.create_table('recall_shipments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('recall_customer_id', sa.Integer(), nullable=False),
        sa.Column('batch_id', sa.Integer(), nullable=False),
        sa.Column('shipped_qty', QTY, nullable=False),
        sa.Column('dispatch_numbers', sa.String(length=300), nullable=True),
        sa.Column('returned_qty', QTY, nullable=False),
        sa.Column('destroyed_qty', QTY, nullable=False),
        sa.Column('unrecoverable_qty', QTY, nullable=False),
        sa.Column('note', sa.String(length=300), nullable=True),
        sa.ForeignKeyConstraint(['recall_customer_id'], ['recall_customers.id']),
        sa.ForeignKeyConstraint(['batch_id'], ['material_batches.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_recall_shipments_recall_customer_id', 'recall_shipments', ['recall_customer_id'])
    op.create_table('recall_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('recall_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('event', sa.String(length=40), nullable=False),
        sa.Column('detail', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['recall_id'], ['recalls.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_recall_events_recall_id', 'recall_events', ['recall_id'])


def downgrade() -> None:
    for ix, t in (('ix_recall_events_recall_id', 'recall_events'), ('ix_recall_shipments_recall_customer_id', 'recall_shipments'),
                  ('ix_recall_customers_recall_id', 'recall_customers'), ('ix_recall_batches_batch_id', 'recall_batches'),
                  ('ix_recall_batches_recall_id', 'recall_batches')):
        op.drop_index(ix, table_name=t)
        if t in ('recall_events', 'recall_shipments', 'recall_customers'):
            op.drop_table(t)
    op.drop_table('recall_batches')
    op.drop_index('ix_recalls_origin_batch_id', table_name='recalls')
    op.drop_index('ix_recalls_status', table_name='recalls')
    op.drop_table('recalls')
