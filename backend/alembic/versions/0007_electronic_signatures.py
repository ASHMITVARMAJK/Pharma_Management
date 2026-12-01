"""electronic signatures (append-only, hash-chained) and the link from approval actions

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-15 18:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('electronic_signatures',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('signer_name', sa.String(length=150), nullable=False),
        sa.Column('employee_code', sa.String(length=30), nullable=False),
        sa.Column('designation', sa.String(length=100), nullable=True),
        sa.Column('department', sa.String(length=100), nullable=True),
        sa.Column('meaning', sa.String(length=150), nullable=False),
        sa.Column('entity_type', sa.String(length=30), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('entity_label', sa.String(length=80), nullable=True),
        sa.Column('comment', sa.String(length=300), nullable=True),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('signed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('prev_hash', sa.String(length=64), nullable=False),
        sa.Column('signature_hash', sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('signature_hash'))
    op.create_index('ix_electronic_signatures_user_id', 'electronic_signatures', ['user_id'])
    op.create_index('ix_electronic_signatures_entity_type', 'electronic_signatures', ['entity_type'])
    op.create_index('ix_electronic_signatures_entity_id', 'electronic_signatures', ['entity_id'])
    with op.batch_alter_table('approval_actions') as b:
        b.add_column(sa.Column('signature_id', sa.Integer(), nullable=True))
        b.create_foreign_key('fk_approval_actions_signature', 'electronic_signatures', ['signature_id'], ['id'])


def downgrade() -> None:
    with op.batch_alter_table('approval_actions') as b:
        b.drop_constraint('fk_approval_actions_signature', type_='foreignkey')
        b.drop_column('signature_id')
    op.drop_index('ix_electronic_signatures_entity_id', table_name='electronic_signatures')
    op.drop_index('ix_electronic_signatures_entity_type', table_name='electronic_signatures')
    op.drop_index('ix_electronic_signatures_user_id', table_name='electronic_signatures')
    op.drop_table('electronic_signatures')
