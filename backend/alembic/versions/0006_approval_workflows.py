"""configurable approval workflows (workflows, approval rounds, approval actions)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-15 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

QTY = sa.Numeric(14, 3, asdecimal=False)


def upgrade() -> None:
    op.create_table('approval_workflows',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('entity_type', sa.String(length=30), nullable=False),
        sa.Column('steps', sa.JSON(), nullable=False),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('entity_type'))
    op.create_table('approval_requests',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('entity_type', sa.String(length=30), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('steps', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('started_by', sa.Integer(), nullable=True),
        sa.Column('amount', QTY, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['started_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_approval_requests_entity_type', 'approval_requests', ['entity_type'])
    op.create_index('ix_approval_requests_entity_id', 'approval_requests', ['entity_id'])
    op.create_index('ix_approval_requests_status', 'approval_requests', ['status'])
    op.create_table('approval_actions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('request_id', sa.Integer(), nullable=False),
        sa.Column('step_seq', sa.Integer(), nullable=False),
        sa.Column('step_name', sa.String(length=80), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(length=10), nullable=False),
        sa.Column('comment', sa.String(length=300), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['request_id'], ['approval_requests.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_approval_actions_request_id', 'approval_actions', ['request_id'])


def downgrade() -> None:
    op.drop_index('ix_approval_actions_request_id', table_name='approval_actions')
    op.drop_table('approval_actions')
    op.drop_index('ix_approval_requests_status', table_name='approval_requests')
    op.drop_index('ix_approval_requests_entity_id', table_name='approval_requests')
    op.drop_index('ix_approval_requests_entity_type', table_name='approval_requests')
    op.drop_table('approval_requests')
    op.drop_table('approval_workflows')
