"""add_operational_units

Revision ID: d4e5f6a7b8c9
Revises: c2d3e4f5a6b7
Create Date: 2026-12-09 06:15:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'c2d3e4f5a6b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'operational_units',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('code', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=True),
        sa.Column('color', sa.String(length=16), nullable=False, server_default='#0ea5e9'),
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_operational_units_code', 'operational_units', ['code'], unique=True)

    op.create_table(
        'operational_unit_rules',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('operational_unit_id', sa.String(length=36), nullable=False),
        sa.Column('fl_pattern', sa.String(length=128), nullable=False),
        sa.Column('match_type', sa.String(length=16), nullable=False, server_default='prefix'),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('notes', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['operational_unit_id'], ['operational_units.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_operational_unit_rules_operational_unit_id',
        'operational_unit_rules',
        ['operational_unit_id'],
        unique=False,
    )
    op.create_index('ix_operational_unit_rules_fl_pattern', 'operational_unit_rules', ['fl_pattern'], unique=False)

    op.add_column(
        'occurrences',
        sa.Column('operational_unit_id', sa.String(length=36), nullable=True),
    )
    op.add_column(
        'occurrences',
        sa.Column('area_operacional', sa.String(length=64), nullable=True),
    )
    try:
        op.create_foreign_key(
            'fk_occurrences_operational_unit_id',
            'occurrences',
            'operational_units',
            ['operational_unit_id'],
            ['id'],
            ondelete='SET NULL',
        )
    except Exception:
        pass
    op.create_index('ix_occurrences_operational_unit_id', 'occurrences', ['operational_unit_id'], unique=False)
    op.create_index('ix_occurrences_area_operacional', 'occurrences', ['area_operacional'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_occurrences_area_operacional', table_name='occurrences')
    op.drop_index('ix_occurrences_operational_unit_id', table_name='occurrences')
    try:
        op.drop_constraint('fk_occurrences_operational_unit_id', 'occurrences', type_='foreignkey')
    except Exception:
        pass
    op.drop_column('occurrences', 'area_operacional')
    op.drop_column('occurrences', 'operational_unit_id')

    op.drop_index('ix_operational_unit_rules_fl_pattern', table_name='operational_unit_rules')
    op.drop_index('ix_operational_unit_rules_operational_unit_id', table_name='operational_unit_rules')
    op.drop_table('operational_unit_rules')

    op.drop_index('ix_operational_units_code', table_name='operational_units')
    op.drop_table('operational_units')
