"""studio branding, cover logo toggle, and default original downloads

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('photographer_profiles', sa.Column('studio_name', sa.String(length=120), nullable=True))
    op.add_column('photographer_profiles', sa.Column('logo_asset_id', sa.String(length=100), nullable=True))
    op.add_column('weddings', sa.Column('show_studio_logo', sa.Boolean(), server_default='1', nullable=False))
    # Avoid rebuilding `weddings` on SQLite (foreign keys reference it); ORM default=True handles new rows on SQLite.
    if op.get_bind().dialect.name != 'sqlite':
        op.alter_column('weddings', 'allow_original_download', server_default='1')


def downgrade():
    if op.get_bind().dialect.name != 'sqlite':
        op.alter_column('weddings', 'allow_original_download', server_default='0')
    with op.batch_alter_table('weddings', schema=None) as batch_op:
        batch_op.drop_column('show_studio_logo')
    with op.batch_alter_table('photographer_profiles', schema=None) as batch_op:
        batch_op.drop_column('logo_asset_id')
        batch_op.drop_column('studio_name')
