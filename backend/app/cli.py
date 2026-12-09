from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import List, Optional

from sqlalchemy import select

from app.db.models import PdfDocument
from app.db.session import async_session_factory
from app.services.occurrence_service import reprocess_documents


async def _run_reprocess_cli(
    *,
    all_documents: bool,
    document_ids: Optional[List[str]],
    filename_filter: Optional[str],
    dry_run: bool,
) -> int:
    async with async_session_factory() as db:
        if dry_run:
            stmt = select(PdfDocument).order_by(
                PdfDocument.report_period_start.asc().nulls_last(),
                PdfDocument.created_at.asc(),
            )
            if document_ids:
                stmt = stmt.where(PdfDocument.id.in_(document_ids))
            elif filename_filter:
                stmt = stmt.where(PdfDocument.filename.ilike(f"%{filename_filter}%"))
            elif not all_documents:
                print("Especifique --all, --document-id ou --filename.")
                return 2

            res = await db.execute(stmt)
            docs = res.scalars().all()
            print(f"[DRY-RUN] {len(docs)} documento(s) elegível(is) para reprocessamento:")
            missing = 0
            for d in docs:
                chosen = d.ocr_storage_path if (d.ocr_storage_path and os.path.exists(d.ocr_storage_path)) else d.storage_path
                exists = bool(chosen and os.path.exists(chosen))
                if not exists:
                    missing += 1
                state = "OK" if exists else "MISSING_FILE"
                print(f"  - {d.id} | {d.filename} | {state} | path={chosen}")
            print(f"[DRY-RUN] Resumo: {len(docs) - missing} pronto(s), {missing} sem arquivo no disco.")
            return 0

        summary = await reprocess_documents(
            db,
            document_ids=document_ids,
            all_documents=all_documents,
            filename_filter=filename_filter,
        )
        print(f"Reprocessamento de PDFs concluído ({summary['total_requested']} solicitado(s)):")
        for it in summary["items"]:
            print(
                f"  [{it['status']}] {it['filename']} ({it['document_id']}): "
                f"extraídas={it['occurrences_extracted']} criadas={it['created_count']} atualizadas={it['updated_count']}"
                + (f" — {it['message']}" if it.get("message") else "")
            )
        print(
            f"Resumo final: reprocessados={summary['reprocessed_count']} | "
            f"arquivos_ausentes={summary['skipped_missing_count']} | erros={summary['error_count']} | "
            f"ocorrencias_criadas={summary['total_created']} | ocorrencias_atualizadas={summary['total_updated']}"
        )
        return 1 if summary["error_count"] > 0 else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ATC Vision — CLI administrativa de manutenção")
    subparsers = parser.add_subparsers(dest="command", required=True)

    rep = subparsers.add_parser(
        "reprocess-pdfs",
        help="Reprocessa PDFs armazenados no servidor preservando flags, status e comentários do ATC.",
    )
    rep.add_argument("--all", action="store_true", help="Reprocessa todos os documentos cadastrados em ordem cronológica.")
    rep.add_argument(
        "--document-id",
        action="append",
        dest="document_ids",
        help="ID específico do documento PDF (pode ser repetido).",
    )
    rep.add_argument("--filename", dest="filename_filter", help="Substring (case-insensitive) do nome do arquivo PDF.")
    rep.add_argument("--dry-run", action="store_true", help="Lista os PDFs elegíveis e valida caminhos no disco sem alterar o banco.")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "reprocess-pdfs":
        if not (args.all or args.document_ids or args.filename_filter):
            parser.error("Informe --all, --document-id ou --filename.")
        return asyncio.run(
            _run_reprocess_cli(
                all_documents=bool(args.all),
                document_ids=args.document_ids,
                filename_filter=args.filename_filter,
                dry_run=bool(args.dry_run),
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
