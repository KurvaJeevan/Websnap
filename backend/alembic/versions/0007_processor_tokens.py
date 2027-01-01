"""add scoped processor_tokens for zero-secret laptop processing

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'processor_tokens',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('wedding_id', sa.String(length=36), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('label', sa.String(length=80), nullable=False, server_default='Laptop processor'),
        sa.Column('created_by', sa.String(length=36), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
        sa.Column('revoked_at', sa.DateTime(), nullable=True),
        sa.Column('last_used_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['wedding_id'], ['weddings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_processor_tokens_wedding_id', 'processor_tokens', ['wedding_id'], unique=False)
    op.create_index('ix_processor_tokens_token_hash', 'processor_tokens', ['token_hash'], unique=True)


def downgrade():
    op.drop_index('ix_processor_tokens_token_hash', table_name='processor_tokens')
    op.drop_index('ix_processor_tokens_wedding_id', table_name='processor_tokens')
    op.drop_table('processor_tokens')
