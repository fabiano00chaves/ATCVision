"""add_report_layout_options

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-09 07:10:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, Sequence[str], None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if 'report_templates' not in set(insp.get_table_names()):
        return

    rt_cols = {col['name'] for col in insp.get_columns('report_templates')}
    if 'orientation' not in rt_cols:
        op.add_column(
            'report_templates',
            sa.Column('orientation', sa.String(length=16), nullable=False, server_default='landscape'),
        )
    if 'page_break_per_group' not in rt_cols:
        op.add_column(
            'report_templates',
            sa.Column('page_break_per_group', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        )
    if 'layout_mode' not in rt_cols:
        op.add_column(
            'report_templates',
            sa.Column('layout_mode', sa.String(length=16), nullable=False, server_default='auto'),
        )
    if 'show_kpis' not in rt_cols:
        op.add_column(
            'report_templates',
            sa.Column('show_kpis', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        )
    if 'hide_empty_fields' not in rt_cols:
        op.add_column(
            'report_templates',
            sa.Column('hide_empty_fields', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if 'report_templates' not in set(insp.get_table_names()):
        return

    rt_cols = {col['name'] for col in insp.get_columns('report_templates')}
    if 'hide_empty_fields' in rt_cols:
        op.drop_column('report_templates', 'hide_empty_fields')
    if 'show_kpis' in rt_cols:
        op.drop_column('report_templates', 'show_kpis')
    if 'layout_mode' in rt_cols:
        op.drop_column('report_templates', 'layout_mode')
    if 'page_break_per_group' in rt_cols:
        op.drop_column('report_templates', 'page_break_per_group')
    if 'orientation' in rt_cols:
        op.drop_column('report_templates', 'orientation')
