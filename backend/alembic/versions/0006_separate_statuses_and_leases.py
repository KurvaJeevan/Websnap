"""separate photo statuses, persistent derivative IDs, and job leases

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('photos', sa.Column('upload_status', sa.String(length=20), server_default='pending', nullable=False))
    op.add_column('photos', sa.Column('processing_status', sa.String(length=20), server_default='pending', nullable=False))
    op.add_column('photos', sa.Column('guest_status', sa.String(length=20), server_default='waiting', nullable=False))
    op.add_column('photos', sa.Column('thumbnail_file_id', sa.String(length=100), nullable=True))
    op.add_column('photos', sa.Column('preview_file_id', sa.String(length=100), nullable=True))
    op.create_index('ix_photos_wedding_guest_status', 'photos', ['wedding_id', 'guest_status'], unique=False)

    # Backfill existing rows from legacy `status` so all already-processed photos stay immediately visible.
    op.execute(
        "UPDATE photos SET upload_status='uploaded', processing_status='completed', guest_status='ready' "
        "WHERE status='processed'"
    )
    op.execute(
        "UPDATE photos SET upload_status='uploaded', processing_status='pending', guest_status='waiting' "
        "WHERE status='uploaded'"
    )
    op.execute(
        "UPDATE photos SET upload_status='failed', processing_status='failed', guest_status='waiting' "
        "WHERE status='failed'"
    )

    for tbl, idx_name in (('upload_jobs', 'ix_upload_jobs_state_lease'), ('processing_jobs', 'ix_proc_jobs_state_lease')):
        op.add_column(tbl, sa.Column('priority', sa.Integer(), server_default='0', nullable=False))
        op.add_column(tbl, sa.Column('locked_until', sa.DateTime(), nullable=True))
        op.add_column(tbl, sa.Column('worker_id', sa.String(length=64), nullable=True))
        op.add_column(tbl, sa.Column('completed_at', sa.DateTime(), nullable=True))
        op.create_index(idx_name, tbl, ['state', 'locked_until'], unique=False)


def downgrade():
    for tbl, idx_name in (('processing_jobs', 'ix_proc_jobs_state_lease'), ('upload_jobs', 'ix_upload_jobs_state_lease')):
        op.drop_index(idx_name, table_name=tbl)
        with op.batch_alter_table(tbl, schema=None) as batch_op:
            batch_op.drop_column('completed_at')
            batch_op.drop_column('worker_id')
            batch_op.drop_column('locked_until')
            batch_op.drop_column('priority')

    op.drop_index('ix_photos_wedding_guest_status', table_name='photos')
    with op.batch_alter_table('photos', schema=None) as batch_op:
        batch_op.drop_column('preview_file_id')
        batch_op.drop_column('thumbnail_file_id')
        batch_op.drop_column('guest_status')
        batch_op.drop_column('processing_status')
        batch_op.drop_column('upload_status')
