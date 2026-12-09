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
    op.add_column(
        'report_templates',
        sa.Column('orientation', sa.String(length=16), nullable=False, server_default='landscape'),
    )
    op.add_column(
        'report_templates',
        sa.Column('page_break_per_group', sa.Boolean(), nullable=False, server_default=sa.text('false')),
    )
    op.add_column(
        'report_templates',
        sa.Column('layout_mode', sa.String(length=16), nullable=False, server_default='auto'),
    )
    op.add_column(
        'report_templates',
        sa.Column('show_kpis', sa.Boolean(), nullable=False, server_default=sa.text('true')),
    )
    op.add_column(
        'report_templates',
        sa.Column('hide_empty_fields', sa.Boolean(), nullable=False, server_default=sa.text('false')),
    )


def downgrade() -> None:
    op.drop_column('report_templates', 'hide_empty_fields')
    op.drop_column('report_templates', 'show_kpis')
    op.drop_column('report_templates', 'layout_mode')
    op.drop_column('report_templates', 'page_break_per_group')
    op.drop_column('report_templates', 'orientation')
