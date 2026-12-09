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
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if 'operational_units' not in tables:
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
    ou_indexes = {idx['name'] for idx in sa.inspect(bind).get_indexes('operational_units')}
    if 'ix_operational_units_code' not in ou_indexes:
        op.create_index('ix_operational_units_code', 'operational_units', ['code'], unique=True)

    if 'operational_unit_rules' not in tables:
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
    our_indexes = {idx['name'] for idx in sa.inspect(bind).get_indexes('operational_unit_rules')}
    if 'ix_operational_unit_rules_operational_unit_id' not in our_indexes:
        op.create_index(
            'ix_operational_unit_rules_operational_unit_id',
            'operational_unit_rules',
            ['operational_unit_id'],
            unique=False,
        )
    if 'ix_operational_unit_rules_fl_pattern' not in our_indexes:
        op.create_index('ix_operational_unit_rules_fl_pattern', 'operational_unit_rules', ['fl_pattern'], unique=False)

    if 'occurrences' in tables:
        insp = sa.inspect(bind)
        occ_cols = {col['name'] for col in insp.get_columns('occurrences')}
        if 'operational_unit_id' not in occ_cols:
            op.add_column(
                'occurrences',
                sa.Column('operational_unit_id', sa.String(length=36), nullable=True),
            )
        if 'area_operacional' not in occ_cols:
            op.add_column(
                'occurrences',
                sa.Column('area_operacional', sa.String(length=64), nullable=True),
            )

        if bind.dialect.name != 'sqlite':
            occ_fks = sa.inspect(bind).get_foreign_keys('occurrences')
            has_ou_fk = any(
                fk.get('name') == 'fk_occurrences_operational_unit_id'
                or (
                    fk.get('referred_table') == 'operational_units'
                    and fk.get('constrained_columns') == ['operational_unit_id']
                )
                for fk in occ_fks
            )
            if not has_ou_fk:
                op.create_foreign_key(
                    'fk_occurrences_operational_unit_id',
                    'occurrences',
                    'operational_units',
                    ['operational_unit_id'],
                    ['id'],
                    ondelete='SET NULL',
                )

        occ_indexes = {idx['name'] for idx in sa.inspect(bind).get_indexes('occurrences')}
        if 'ix_occurrences_operational_unit_id' not in occ_indexes:
            op.create_index('ix_occurrences_operational_unit_id', 'occurrences', ['operational_unit_id'], unique=False)
        if 'ix_occurrences_area_operacional' not in occ_indexes:
            op.create_index('ix_occurrences_area_operacional', 'occurrences', ['area_operacional'], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if 'occurrences' in tables:
        occ_indexes = {idx['name'] for idx in insp.get_indexes('occurrences')}
        if 'ix_occurrences_area_operacional' in occ_indexes:
            op.drop_index('ix_occurrences_area_operacional', table_name='occurrences')
        if 'ix_occurrences_operational_unit_id' in occ_indexes:
            op.drop_index('ix_occurrences_operational_unit_id', table_name='occurrences')

        if bind.dialect.name != 'sqlite':
            for fk in sa.inspect(bind).get_foreign_keys('occurrences'):
                fk_name = fk.get('name')
                if fk_name and (
                    fk_name == 'fk_occurrences_operational_unit_id'
                    or (
                        fk.get('referred_table') == 'operational_units'
                        and fk.get('constrained_columns') == ['operational_unit_id']
                    )
                ):
                    op.drop_constraint(fk_name, 'occurrences', type_='foreignkey')

        occ_cols = {col['name'] for col in sa.inspect(bind).get_columns('occurrences')}
        if 'area_operacional' in occ_cols:
            op.drop_column('occurrences', 'area_operacional')
        if 'operational_unit_id' in occ_cols:
            op.drop_column('occurrences', 'operational_unit_id')

    if 'operational_unit_rules' in tables:
        our_indexes = {idx['name'] for idx in sa.inspect(bind).get_indexes('operational_unit_rules')}
        if 'ix_operational_unit_rules_fl_pattern' in our_indexes:
            op.drop_index('ix_operational_unit_rules_fl_pattern', table_name='operational_unit_rules')
        if 'ix_operational_unit_rules_operational_unit_id' in our_indexes:
            op.drop_index('ix_operational_unit_rules_operational_unit_id', table_name='operational_unit_rules')
        op.drop_table('operational_unit_rules')

    if 'operational_units' in tables:
        ou_indexes = {idx['name'] for idx in sa.inspect(bind).get_indexes('operational_units')}
        if 'ix_operational_units_code' in ou_indexes:
            op.drop_index('ix_operational_units_code', table_name='operational_units')
        op.drop_table('operational_units')
