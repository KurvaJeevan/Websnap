"""add gallery QR kind, photo EXIF taken_at, and drop unused person_appearances

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('qr_access_tokens', sa.Column('kind', sa.String(length=20), server_default='selfie', nullable=False))
    op.add_column('photos', sa.Column('taken_at', sa.DateTime(), nullable=True))
    op.create_index(op.f('ix_photos_taken_at'), 'photos', ['taken_at'], unique=False)
    op.drop_index(op.f('ix_person_appearances_wedding_id'), table_name='person_appearances')
    op.drop_table('person_appearances')


def downgrade():
    op.create_table(
        'person_appearances',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('photo_id', sa.String(length=36), nullable=False),
        sa.Column('wedding_id', sa.String(length=36), nullable=False),
        sa.Column('bbox', sa.String(length=100), nullable=True),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('rel_height', sa.Float(), nullable=True),
        sa.Column('dominant_color', sa.String(length=24), nullable=True),
        sa.Column('embedding', sa.LargeBinary(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['photo_id'], ['photos.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['wedding_id'], ['weddings.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_person_appearances_wedding_id'), 'person_appearances', ['wedding_id'], unique=False)
    op.drop_index(op.f('ix_photos_taken_at'), table_name='photos')
    with op.batch_alter_table('photos', schema=None) as batch_op:
        batch_op.drop_column('taken_at')
    with op.batch_alter_table('qr_access_tokens', schema=None) as batch_op:
        batch_op.drop_column('kind')
