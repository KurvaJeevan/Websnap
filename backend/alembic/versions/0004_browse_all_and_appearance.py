"""browse-all guest setting and person appearance signatures

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('weddings', sa.Column('allow_guest_browse_all', sa.Boolean(), server_default='0', nullable=False))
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


def downgrade():
    op.drop_index(op.f('ix_person_appearances_wedding_id'), table_name='person_appearances')
    op.drop_table('person_appearances')
    with op.batch_alter_table('weddings', schema=None) as batch_op:
        batch_op.drop_column('allow_guest_browse_all')
