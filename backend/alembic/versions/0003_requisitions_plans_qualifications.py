"""requisitions, production plans, supplier documents, qualifications, regulatory fields

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-13 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

QTY = sa.Numeric(14, 3, asdecimal=False)


def upgrade() -> None:
    op.create_table('requisitions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('pr_number', sa.String(length=30), nullable=True),
        sa.Column('department_id', sa.Integer(), nullable=True),
        sa.Column('requested_by', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('priority', sa.String(length=10), nullable=False),
        sa.Column('needed_by', sa.Date(), nullable=True),
        sa.Column('justification', sa.String(length=500), nullable=True),
        sa.Column('decided_by', sa.Integer(), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('decision_comment', sa.String(length=300), nullable=True),
        sa.Column('po_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['decided_by'], ['users.id']),
        sa.ForeignKeyConstraint(['department_id'], ['departments.id']),
        sa.ForeignKeyConstraint(['po_id'], ['purchase_orders.id']),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('pr_number'))
    op.create_index('ix_requisitions_department_id', 'requisitions', ['department_id'])
    op.create_index('ix_requisitions_status', 'requisitions', ['status'])

    op.create_table('requisition_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('requisition_id', sa.Integer(), nullable=False),
        sa.Column('material_id', sa.Integer(), nullable=False),
        sa.Column('quantity', QTY, nullable=False),
        sa.ForeignKeyConstraint(['material_id'], ['materials.id']),
        sa.ForeignKeyConstraint(['requisition_id'], ['requisitions.id']),
        sa.PrimaryKeyConstraint('id'))

    op.create_table('production_plans',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plan_number', sa.String(length=30), nullable=True),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('planned_qty', QTY, nullable=False),
        sa.Column('planned_start', sa.Date(), nullable=False),
        sa.Column('planned_end', sa.Date(), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('department_id', sa.Integer(), nullable=True),
        sa.Column('notes', sa.String(length=500), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('approved_by', sa.Integer(), nullable=True),
        sa.Column('mo_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['department_id'], ['departments.id']),
        sa.ForeignKeyConstraint(['mo_id'], ['manufacturing_orders.id']),
        sa.ForeignKeyConstraint(['product_id'], ['materials.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plan_number'))
    op.create_index('ix_production_plans_department_id', 'production_plans', ['department_id'])
    op.create_index('ix_production_plans_status', 'production_plans', ['status'])

    op.create_table('supplier_documents',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('supplier_id', sa.Integer(), nullable=False),
        sa.Column('doc_type', sa.String(length=30), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('reference_no', sa.String(length=80), nullable=True),
        sa.Column('issued_date', sa.Date(), nullable=True),
        sa.Column('expiry_date', sa.Date(), nullable=True),
        sa.Column('file_name', sa.String(length=255), nullable=False),
        sa.Column('stored_name', sa.String(length=80), nullable=False),
        sa.Column('content_type', sa.String(length=100), nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('uploaded_by', sa.Integer(), nullable=False),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['supplier_id'], ['suppliers.id']),
        sa.ForeignKeyConstraint(['uploaded_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_supplier_documents_supplier_id', 'supplier_documents', ['supplier_id'])
    op.create_index('ix_supplier_documents_expiry_date', 'supplier_documents', ['expiry_date'])

    op.create_table('qualifications',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('issuing_body', sa.String(length=150), nullable=True),
        sa.Column('reference_no', sa.String(length=80), nullable=True),
        sa.Column('obtained_date', sa.Date(), nullable=True),
        sa.Column('expiry_date', sa.Date(), nullable=True),
        sa.Column('notes', sa.String(length=300), nullable=True),
        sa.Column('recorded_by', sa.Integer(), nullable=False),
        sa.Column('verified_by', sa.Integer(), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['recorded_by'], ['users.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['verified_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_qualifications_user_id', 'qualifications', ['user_id'])
    op.create_index('ix_qualifications_expiry_date', 'qualifications', ['expiry_date'])

    with op.batch_alter_table('purchase_orders') as b:
        b.add_column(sa.Column('expected_date', sa.Date(), nullable=True))
    with op.batch_alter_table('documents') as b:
        b.add_column(sa.Column('authority', sa.String(length=150), nullable=True))
        b.add_column(sa.Column('reference_no', sa.String(length=80), nullable=True))
        b.add_column(sa.Column('valid_until', sa.Date(), nullable=True))
        b.create_index('ix_documents_valid_until', ['valid_until'])


def downgrade() -> None:
    with op.batch_alter_table('documents') as b:
        b.drop_index('ix_documents_valid_until')
        b.drop_column('valid_until')
        b.drop_column('reference_no')
        b.drop_column('authority')
    with op.batch_alter_table('purchase_orders') as b:
        b.drop_column('expected_date')
    op.drop_table('qualifications')
    op.drop_table('supplier_documents')
    op.drop_table('production_plans')
    op.drop_table('requisition_items')
    op.drop_table('requisitions')
