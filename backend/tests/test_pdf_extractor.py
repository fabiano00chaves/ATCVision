from __future__ import annotations

try:
    import pymupdf as fitz
except ImportError:
    import fitz
import pytest

from app.services.pdf_extractor import (
    arvore_from_fl,
    clean_spaces,
    extract_from_document,
    normalize_functional_location,
    normalize_number,
    normalize_planning_group,
    normalize_turno,
    parse_date,
    parse_datetime,
    parse_minutes,
    parse_time,
)


def test_normalizations():
    # Number normalization
    assert normalize_number("90003949961.0") == "900039499610"
    assert normalize_number("900005123456") == "900005123456"
    assert normalize_number("123") is None

    # Functional location normalization
    assert normalize_functional_location("BT-ST-SLMI-21-13-02-7B") == "BT-ST-SLM1-21-13-02-7B"
    assert normalize_functional_location("BT-ST-COMO-01-02") == "BT-ST-COM0-01-02"
    assert normalize_functional_location("BT-ST-BOFI-10") == "BT-ST-BOF1-10"
    assert normalize_functional_location("BT-ST-CCSI-05") == "BT-ST-CCS1-05"
    assert arvore_from_fl("BT-ST-SLM1-21-13-02-7B") == "SLM1"
    assert arvore_from_fl("BT-ST-BOF1-10") == "BOF1"

    # Planning group normalization
    assert normalize_planning_group("058/ ATOO") == "058/AT00"
    assert normalize_planning_group("184/ AT0O") == "184/AT00"
    assert normalize_planning_group("068 ATOO") == "068/AT00"

    # Turno normalization
    assert normalize_turno("Turno A") == "Turno A"
    assert normalize_turno("A") == "Turno A"
    assert normalize_turno("D - Dia") == "D Dia"
    assert normalize_turno("N - Noite") == "N Noite"

    # Time / Date
    assert parse_date("26.10.2026") is not None
    assert parse_time("06:30") is not None
    assert parse_minutes("90 MIN") == 90.0
    assert parse_minutes("1,5 H") == 90.0


def test_extraction_all_four_sap_pm_types():
    # Create an in-memory PDF with all 4 SAP PM variations across 2 pages
    doc = fitz.open()

    # Page 1
    p1 = doc.new_page(width=595, height=842)
    # Header noise
    p1.insert_text((36, 36), "ArcelorMittal Tubarão", fontsize=10)
    p1.insert_text((36, 50), "Relatório diário de turno : Data: 26.10.2026 06:00:00 até 27.10.2026 06:00:00", fontsize=10)

    # 1. Corretiva
    p1.insert_text((36, 90), "900005111111 Falha no virador de panela  Manut. Corr.-Mau func.  Imediato", fontsize=9)
    p1.insert_text((36, 105), "Ordem : 900039111111   Status : LIBE CONF   Prioridade : Imediato", fontsize=9)
    p1.insert_text((36, 120), "Data da abertura : 26.10.2026  Creation Time : 08:30:00   Turno : Turno A", fontsize=9)
    p1.insert_text((36, 135), "Reportado por : STGEET01   Grupo de planejamento : 058/ ATOO", fontsize=9)
    p1.insert_text((36, 150), "Posição funcional : BT-ST-SLMI-21-13-02-7B Virador de Panela", fontsize=9)
    p1.insert_text((36, 165), "Defeito : Curto-circuito   Causa : Cabo rompido por fagulha", fontsize=9)
    p1.insert_text((36, 180), "Início da avaria : 26.10.2026 08:30:00   Fim da avaria : 26.10.2026 09:30:00", fontsize=9)
    p1.insert_text((36, 195), "Tempo da pane : 60 MIN", fontsize=9)
    p1.insert_text((36, 210), "Descrição longa da notificação :", fontsize=9)
    p1.insert_text((36, 225), "Virador parou durante basculamento. Realizada troca do chicote do sensor.", fontsize=9)
    p1.insert_text((36, 245), "Confirmações :", fontsize=9)
    p1.insert_text((36, 260), "26.10.2026 09:30 TURNO ELET ACIA 12345 João Silva 60 MIN", fontsize=9)

    # 2. Notificação Geral (Edge Rule 1: nota one line ABOVE marker)
    p1.insert_text((36, 300), "900005222222 Inspeção dos bornes de aterramento", fontsize=9)
    p1.insert_text((36, 315), "Notificação geral  Geral   Serviços auxiliares e administrativos", fontsize=9)
    p1.insert_text((36, 330), "Ordem : 900039222222   Status : LIBE   Prioridade : Geral", fontsize=9)
    p1.insert_text((36, 345), "Data da abertura : 26.10.2026  Creation Time : 10:00:00   Turno : Turno B", fontsize=9)
    p1.insert_text((36, 360), "Reportado por : STGEMT01   Grupo de planejamento : 184/ AT0O", fontsize=9)
    p1.insert_text((36, 375), "Posição funcional : BT-ST-BOFI-01-02-03 Clarificador", fontsize=9)

    # Page 1 footer noise
    p1.insert_text((500, 820), "1 / 2", fontsize=9)

    # Page 2
    p2 = doc.new_page(width=595, height=842)

    # 3. Preventiva Baseada em Condição
    p2.insert_text((36, 50), "900005333333 Manut. Prev. Bas. Co.  Revisão semestral do carro de transferência", fontsize=9)
    p2.insert_text((36, 65), "Ordem : 900039333333   Status : LIBE   Prioridade : Normal", fontsize=9)
    p2.insert_text((36, 80), "Data da abertura : 26.10.2026  Creation Time : 14:00:00   Turno : Turno C", fontsize=9)
    p2.insert_text((36, 95), "Reportado por : STGEET01   Grupo de planejamento : 058/AT00", fontsize=9)
    p2.insert_text((36, 110), "Posição funcional : BT-ST-CCSI-05-10-00 Carro Transferência", fontsize=9)
    p2.insert_text((36, 125), "Operações :", fontsize=9)
    p2.insert_text((36, 140), "0010 Bloqueio de energia conforme Regras de Ouro", fontsize=9)
    p2.insert_text((36, 155), "0020 Lubrificação das guias e teste de isolação", fontsize=9)
    p2.insert_text((36, 175), "By-pass ou Jumps Anormais : Jumper provisório no sensor fim de curso da tampa", fontsize=9)

    # 4. Preventiva Tempo/Contador (Edge Rule 2: NO NOTA, uses Data de início and Centro de trabalho)
    p2.insert_text((36, 230), "Manut Prev (tempo/contador)  Troca periódica de filtro de ar", fontsize=9)
    p2.insert_text((36, 245), "Ordem : 900039444444   Status : LIBE", fontsize=9)
    p2.insert_text((36, 260), "Data de início : 26.10.2026  Hora de início : 16:00:00   Turno : D - Dia", fontsize=9)
    p2.insert_text((36, 275), "Centro de trabalho : STGEMT01   Grupo de planejamento : 068 ATOO", fontsize=9)
    p2.insert_text((36, 290), "Posição funcional : BT-ST-COM0-01-01 Compressor Central", fontsize=9)

    # Page 2 footer noise
    p2.insert_text((500, 820), "2 / 2", fontsize=9)

    result = extract_from_document(doc)
    assert result.page_count == 2
    assert len(result.occurrences) == 4

    # Verify occurrence 1 (Corretiva)
    occ1 = next(o for o in result.occurrences if o.numero_ordem == "900039111111")
    assert occ1.tipo_ocorrencia == "CORRETIVA"
    assert occ1.numero_nota == "900005111111"
    assert occ1.posicao_funcional == "BT-ST-SLM1-21-13-02-7B"  # Prefix fixed
    assert occ1.arvore_planta == "SLM1"
    assert occ1.teve_pane is True
    assert occ1.duracao_pane_min == 60.0
    assert occ1.especialidade == "ELETRICA"
    assert "field_bboxes" in occ1.to_dict()
    assert "posicao_funcional" in occ1.field_bboxes

    # Verify occurrence 2 (Notificação Geral with lookahead nota)
    occ2 = next(o for o in result.occurrences if o.numero_ordem == "900039222222")
    assert occ2.tipo_ocorrencia == "NOTIFICACAO_GERAL"
    assert occ2.numero_nota == "900005222222"
    assert occ2.posicao_funcional == "BT-ST-BOF1-01-02-03"  # Prefix fixed
    assert occ2.especialidade == "MECANICA"

    # Verify occurrence 3 (Preventiva Condicional with Operations and Jump)
    occ3 = next(o for o in result.occurrences if o.numero_ordem == "900039333333")
    assert occ3.tipo_ocorrencia == "PREVENTIVA_CONDICAO"
    assert occ3.tem_jump_force is True
    assert "Jumper provisório" in (occ3.detalhe_jump_tarefas or "")
    assert len(occ3.operacoes) >= 2
    assert "Revisão semestral" in occ3.titulo

    # Verify occurrence 4 (Preventiva Tempo/Contador without Nota)
    occ4 = next(o for o in result.occurrences if o.numero_ordem == "900039444444")
    assert occ4.tipo_ocorrencia == "PREVENTIVA_TEMPO"
    assert occ4.numero_nota is None
    assert occ4.turno == "D Dia"
    assert occ4.posicao_funcional == "BT-ST-COM0-01-01"
    assert "Troca periódica" in occ4.titulo


def test_real_sap_pm_layout_orders_900040_titles_paired_headers_and_objeto_section():
    """Tests real ArcelorMittal SAP PM layout patterns: 900040xxxx orders, paired Nota+Ordem lines,
    split Manut Prev (tempo/contador), title extraction without 'Imediato'/'Uma vez' noise,
    long operation > 2000 chars, and 'Objeto :' separation from Confirmações.
    """
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    y = 40
    def add(txt: str, x: int = 42):
        nonlocal y
        p1.insert_text((x, y), txt, fontsize=8.5)
        y += 12

    # 1. Split Manut Prev + (tempo/contador) with >2200 char operation text
    add("Manut Prev  900039263466 LIMPEZA DA STAND DO 4460-1006")
    add("(tempo/contador)  Programada Impedimentos não Previstos Ordem")
    add("Data de início : 07.12.2026  Hora de início : 08:00:00")
    add("Posição funcional : BT-ST-COM0-BU-ZD-16-01")
    add("Operação")
    add("0010 LIMPEZA COMPLETA DA STAND  Duração : 1  2,5 HOR")
    for step in range(1, 45):
        add(f"{step:02d}- Procedimento detalhado de limpeza tecnica etapa {step} com especificacao completa.")
    add("Confirmações")
    add("07.12.2026 09:00:00 TURNO ELET ACIA 30014403 TECNICO A 60 MIN")
    add("07.12.2026  09:54:42  30014403")
    add("REALIZADO CONFORME OM")

    # 2. Corretiva with 900040xxxx paired Ordem line and Objeto : without timestamped log (on p2)
    p1b = doc.new_page(width=595, height=842)
    y = 40
    def add1b(txt: str):
        nonlocal y
        p1b.insert_text((42, y), txt, fontsize=8.5)
        y += 12

    add1b("Manut.Corr.-Mau func 900005350843 44PR09 # Caçamba / içamento.")
    add1b("Imediato")
    add1b("A ser processada")
    add1b("Manutenção Corr. - 900040311568 44PR09 # Caçamba / içamento.")
    add1b("Imediata  Ordem Planejada Ordem Confirmada Impedimentos não")
    add1b("Data da abertura: 07.12.2026  Creation Time : 10:11:34  Turno : Turno A")
    add1b("Reportado por : STGEET01  Grupo de planejamento : 077 / AT00")
    add1b("Posição funcional : BT-ST-CCS1-CR-05-CC")
    add1b("Descrição longa da notificação")
    add1b("07.12.2026 10:16:37 ZBRZ (50019048)")
    add1b("Relatado pela operação problema no comando de içamento.")
    add1b("Confirmações")
    add1b("07.12.2026 07:00:00 TURNO ELET ACIA 50019048 MARTINELLE GUNTH 60 MIN")
    add1b("Objeto :")
    add1b("Defeito : Falha de função")
    add1b("Causa : Fora do padrão")

    # 3. Preventiva Baseada em Condição paired Nota + Ordem lines must stay ONE record
    p2 = doc.new_page(width=595, height=842)
    y = 40
    def add2(txt: str):
        nonlocal y
        p2.insert_text((42, y), txt, fontsize=8.5)
        y += 12

    add2("Manut. Prev. Bas. Co 900005274347 TURN-MES-TROCAR AMORT/ACOPL GUMME R25 V1")
    add2("Anomalia vermelha de ronda de inspeção")
    add2("A ser processada")
    add2("Manut. Prev. Baseada 900039928452 TURN-MES-TROCAR AMORT/ACOPL GUMME R25 V1")
    add2("condição  Ordem Programada Impedimentos não Previstos Ordem")
    add2("Data da abertura: 10.11.2026  Creation Time : 13:13:12  Turno : E - Manhã")
    add2("Posição funcional : BT-ST-CCS1-05-09-06-02")
    add2("Descrição longa da notificação")
    add2("MOTIVO DA ATIVIDADE: AMORTECEDOR DANIFICADO")
    add2("Confirmações")
    add2("07.12.2026 22:00:00 TURNO MEC ACIA 30014385 FERNANDO BRUN 60 MIN")
    add2("07.12.2026  23:09:41  30014385")
    add2("TROCA REALIZADA COM SUCESSO.")

    # 4. Notificação geral with 900040xxxx paired Ordem line
    add2("Notificação geral  900005351874 MLC03# Painel da Barra Falsa 6")
    add2("Geral")
    add2("A ser processada")
    add2("Serviços auxiliares e 900040313695 MLC03# Painel da Barra Falsa 6")
    add2("administrativos  Ordem Planejada")
    add2("Data da abertura: 07.12.2026  Creation Time : 17:14:39  Turno : Turno A")
    add2("Posição funcional : BT-ST-CCS3-06-01-02-02-01")

    res = extract_from_document(doc)
    assert len(res.occurrences) == 4

    o1, o2, o3, o4 = res.occurrences
    assert o1.tipo_ocorrencia == "PREVENTIVA_TEMPO"
    assert o1.numero_ordem == "900039263466"
    assert o1.titulo == "LIMPEZA DA STAND DO 4460-1006"
    assert len(o1.operacoes[0]["descricao"]) > 2200

    assert o2.tipo_ocorrencia == "CORRETIVA"
    assert o2.numero_nota == "900005350843"
    assert o2.numero_ordem == "900040311568"
    assert o2.titulo == "44PR09 # Caçamba / içamento."
    assert o2.prioridade_sap == "Imediato"
    assert o2.defeito == "Falha de função"
    assert o2.causa == "Fora do padrão"
    assert not (o2.texto_confirmacao and "Objeto :" in o2.texto_confirmacao)

    assert o3.tipo_ocorrencia == "PREVENTIVA_CONDICAO"
    assert o3.numero_nota == "900005274347"
    assert o3.numero_ordem == "900039928452"
    assert o3.titulo == "TURN-MES-TROCAR AMORT/ACOPL GUMME R25 V1"
    assert o3.texto_confirmacao and "TROCA REALIZADA COM SUCESSO." in o3.texto_confirmacao

    assert o4.tipo_ocorrencia == "NOTIFICACAO_GERAL"
    assert o4.numero_nota == "900005351874"
    assert o4.numero_ordem == "900040313695"
    assert o4.titulo == "MLC03# Painel da Barra Falsa 6"


def test_real_sap_status_objetos_dual_defeito_conf_dedup_jump_elim_and_multispace_bbox():
    """Covers Portuguese status phrases, columnar Lista de objetos wrapping, right-col Defeito/Causa split,
    indented confirmation title-echo suppression, multi-space title bbox, and Ações eliminação Jump/Force.
    """
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)

    # Record 1: Multi-space title, dual-col Defeito/Causa, columnar Lista de objetos, per-row conf title echoes,
    # and Ações eliminação Jump e Force RETIRADO FORÇE
    p1.insert_text((42.5, 40), "Notificação geral", fontsize=8.5)
    p1.insert_text((170.4, 40), "900005310615", fontsize=8.5)
    p1.insert_text((252.2, 40), "CONV.1  FALHA FECHAMENTO", fontsize=8.5)
    p1.insert_text((42.5, 52), "Geral", fontsize=8.5)
    p1.insert_text((252.2, 52), "A ser processada", fontsize=8.5)
    p1.insert_text((42.5, 64), "Serviços auxiliares e", fontsize=8.5)
    p1.insert_text((170.4, 64), "900040118073", fontsize=8.5)
    p1.insert_text((252.2, 64), "CONV.1  FALHA FECHAMENTO", fontsize=8.5)
    p1.insert_text((42.5, 76), "administrativos", fontsize=8.5)
    p1.insert_text((252.2, 76), "Ordem Aberta Ordem Confirmada", fontsize=8.5)
    p1.insert_text((42.5, 92), "Data da abertura:  24.11.2026  Grupo de planejamento : 049 / AT00", fontsize=8.5)
    p1.insert_text((42.5, 104), "Creation Time :  05:27:09  Reportado por : STGEET01", fontsize=8.5)
    p1.insert_text((42.5, 116), "Turno : Turno A  Reportado por (pessoa) : GOBBI FERNANDO", fontsize=8.5)
    p1.insert_text((42.5, 132), "Posição funcional : BT-ST-BOF1-01-07-02-7P", fontsize=8.5)
    p1.insert_text((42.5, 152), "Confirmações", fontsize=8.5)
    p1.insert_text((42.5, 164), "24.11.2026 04:00:00 TURNO ELET ACIA 50014752 GOBBI FERNANDO 60 MIN", fontsize=8.5)
    p1.insert_text((99.2, 176), "CONV.1 FALHA FECHAMENTO", fontsize=8.5)
    p1.insert_text((42.5, 188), "24.11.2026 04:00:00 TURNO ELET ACIA 50019041 IVAN RAMOS 60 MIN", fontsize=8.5)
    p1.insert_text((99.2, 200), "CONV.1 FALHA FECHAMENTO", fontsize=8.5)
    p1.insert_text((42.5, 218), "Objeto :", fontsize=8.5)
    p1.insert_text((42.5, 230), "Defeito :", fontsize=8.5)
    p1.insert_text((91.1, 230), "Falha de função", fontsize=8.5)
    p1.insert_text((453.5, 230), "FECHAMENTO FORA DA POSIÇÃO", fontsize=8.5)
    p1.insert_text((42.5, 242), "Causa :", fontsize=8.5)
    p1.insert_text((99.2, 242), "Fora do padrão", fontsize=8.5)
    p1.insert_text((453.5, 242), "FALHA NO FECHAMENTO", fontsize=8.5)
    p1.insert_text((42.5, 260), "Tarefas", fontsize=8.5)
    p1.insert_text((42.5, 272), "Ações eliminação Jump e Force  RETIRADO FORÇE", fontsize=8.5)
    p1.insert_text((42.5, 284), "By-pass ou Jump Anormais  FORÇE NA INDICAÇÃO DE TRAVA FECHADA", fontsize=8.5)
    p1.insert_text((42.5, 304), "Lista de objetos", fontsize=8.5)
    p1.insert_text((42.5, 316), "Ordenar  Posição funcional  Descrição :  Equipamento :  Description", fontsize=8.5)
    p1.insert_text((99.2, 326), ":", fontsize=8.5)
    p1.insert_text((99.2, 338), "BT-ST-BOF1-01-07-", fontsize=8.5)
    p1.insert_text((212.6, 338), "LIMITES DO", fontsize=8.5)
    p1.insert_text((99.2, 348), "02-7P", fontsize=8.5)
    p1.insert_text((212.6, 348), "IÇAMENTO", fontsize=8.5)

    # Record 2: Preventiva Condicional with Anomalia vermelha priority and non-title short confirmation
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((42.5, 40), "Manut. Prev. Bas. Co  900005274347  TURN-MES-TROCAR GUMME", fontsize=8.5)
    p2.insert_text((42.5, 52), "Anomalia vermelha de ronda de inspeção", fontsize=8.5)
    p2.insert_text((252.2, 62), "A ser processada", fontsize=8.5)
    p2.insert_text((42.5, 74), "Manut. Prev. Baseada  900039928452  TURN-MES-TROCAR GUMME", fontsize=8.5)
    p2.insert_text((42.5, 86), "condição", fontsize=8.5)
    p2.insert_text((252.2, 86), "Ordem Programada Impedimentos não Previstos Ordem", fontsize=8.5)
    p2.insert_text((42.5, 102), "Data da abertura: 10.11.2026  Creation Time : 13:13:12  Turno : E - Manhã", fontsize=8.5)
    p2.insert_text((42.5, 114), "Posição funcional : BT-ST-CCS1-05-09-06-02", fontsize=8.5)
    p2.insert_text((42.5, 134), "Confirmações", fontsize=8.5)
    p2.insert_text((42.5, 146), "07.12.2026 22:00:00 TURNO MEC ACIA 30014385 BRUNO 60 MIN", fontsize=8.5)
    p2.insert_text((99.2, 158), "REALIZADO", fontsize=8.5)
    p2.insert_text((42.5, 170), "07.12.2026 23:00:00 TURNO MEC ACIA 50019420 CELIO 60 MIN", fontsize=8.5)
    p2.insert_text((99.2, 182), "REALIZADO", fontsize=8.5)
    p2.insert_text((42.5, 194), "07.12.2026 23:09:41 30014385", fontsize=8.5)
    p2.insert_text((42.5, 206), "TROCA CONCLUIDA.", fontsize=8.5)

    res = extract_from_document(doc)
    assert len(res.occurrences) == 2

    o1, o2 = res.occurrences
    assert o1.titulo == "CONV.1 FALHA FECHAMENTO"
    assert "titulo" in o1.field_bboxes
    assert o1.status_ordem and "Ordem Aberta" in o1.status_ordem and "Ordem Confirmada" in o1.status_ordem
    assert o1.defeito == "Falha de função"
    assert o1.causa == "Fora do padrão"
    assert o1.observacoes_objeto and "FECHAMENTO FORA DA POSIÇÃO" in o1.observacoes_objeto
    assert "BT-ST-BOF1-01-07-" not in (o1.observacoes_objeto or "")
    assert o1.objetos == [
        {
            "ordem": None,
            "posicao_funcional": "BT-ST-BOF1-01-07-02-7P",
            "descricao": "LIMITES DO IÇAMENTO",
            "equipamento": None,
            "description": None,
        }
    ]
    assert o1.descricao_curta_objeto == "LIMITES DO IÇAMENTO"
    assert o1.texto_confirmacao is None
    assert o1.tem_jump_force is True
    assert o1.jump_status == "RETIRADO"
    assert o1.detalhe_jump_tarefas and "RETIRADO FORÇE" in o1.detalhe_jump_tarefas

    assert o2.prioridade_sap == "Anomalia vermelha de ronda de inspeção"
    assert o2.status_ordem and "Ordem Programada" in o2.status_ordem
    assert o2.texto_confirmacao is not None
    assert o2.texto_confirmacao.count("REALIZADO") == 1
    assert "TROCA CONCLUIDA." in o2.texto_confirmacao


def test_strip_sap_header_status_pollution_in_pf_and_objeto_desc():
    """Ensures leaked SAP header/status tokens never pollute PF or Objeto short descriptions."""
    from app.services.pdf_extractor import strip_sap_header_status_pollution

    polluted_1 = (
        "SENS: FREQ. 1 MESES (QUA) Ordem Programada Material e Ferramentas disponi "
        "Ordem Confirmada Grupo de planejamento : Centro de trabalho"
    )
    assert strip_sap_header_status_pollution(polluted_1) == "SENS: FREQ. 1 MESES (QUA)"

    polluted_2 = "Data de início 09.12.2026 Grupo de planejamento : 064 / AT00"
    assert strip_sap_header_status_pollution(polluted_2) is None

    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_text((42, 30), "Manut.Corr.-Mau func 900005331452 INSPECAO TERMOGRAFICA PAINEL", fontsize=8.5)
    pg.insert_text((42, 42), "Manutenção Corr. - 900040331452 INSPECAO TERMOGRAFICA PAINEL", fontsize=8.5)
    pg.insert_text((42, 55), "Data de início 09.12.2026 Grupo de planejamento : 064 / AT00", fontsize=8.5)
    pg.insert_text((42, 70), "Posição funcional : BT-ST-SLM1-01-03-04", fontsize=8.5)
    pg.insert_text((42, 85), "Lista de objetos :", fontsize=8.5)
    pg.insert_text(
        (215, 100),
        "SENS: FREQ. 1 MESES Ordem Programada Material e Ferramentas disponi Ordem Confirmada",
        fontsize=8.5,
    )
    res = extract_from_document(doc)
    doc.close()

    assert len(res.occurrences) == 1
    occ = res.occurrences[0]
    if occ.descricao_curta_objeto:
        assert "SENS: FREQ. 1 MESES" in occ.descricao_curta_objeto
        assert "Ordem Programada" not in occ.descricao_curta_objeto
        assert "Material e Ferramentas" not in occ.descricao_curta_objeto
    if occ.descricao_posicao_funcional:
        assert "Grupo de planejamento" not in occ.descricao_posicao_funcional
        assert "Data de início" not in occ.descricao_posicao_funcional


def test_vector_outlined_pages_selective_ocr_and_noise_resilience(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Regression coverage for #192/#194:
    1. pages_needing_ocr detects vector-outlined pages (chars=0, imgs=0, draws>10) and skips native-text / blank pages.
    2. run_ocr rasterizes ONLY target pages with '--force-ocr' preserving dimensions, then merges with native pages.
    3. Extraction handles OCR punctuation/spacing noise ('Manut .Corr.-Mau func', '05:44 :00', 'ATOO', 'STGEMTO1').
    """
    import shutil
    import subprocess
    from datetime import datetime
    from pathlib import Path
    from types import SimpleNamespace
    from app.services import pdf_extractor as pe

    src_pdf = tmp_path / "mixed_vector.pdf"
    dst_pdf = tmp_path / "mixed_vector_ocr.pdf"

    d = fitz.open()
    # Page 1: Native SAP text + OCR punctuation/spacing noise
    p1 = d.new_page(width=595, height=842)
    p1.insert_text((42, 30), "ArcelorMittal  13.03.2026  05:44 :00", fontsize=8.5)
    p1.insert_text((42, 42), "Relatório de turno :  Data : 12.03.2026 06:00:00 - 13.03.2026 06:00:00", fontsize=8.5)
    p1.insert_text((42, 60), "Manut .Corr.-Mau func 900004593355 KR2 - CARRO BASCULANTE", fontsize=8.5)
    p1.insert_text((42, 74), "Manutenção Corr. - 900036237890 KR2 - CARRO BASCULANTE", fontsize=8.5)
    p1.insert_text((42, 88), "Data da abertura: 12.03.2026  Grupo de planejamento : 049 / ATOO", fontsize=8.5)
    p1.insert_text((42, 102), "Creation Time : 05:02:35  Reportado por : STGEMTO1", fontsize=8.5)
    p1.insert_text((42, 116), "Posição funcional : BT-ST-BOF1-01-13- SM-10", fontsize=8.5)

    # Page 2: Vector-outlined only (0 chars, >10 drawings, 0 images)
    p2 = d.new_page(width=595, height=842)
    for k in range(15):
        p2.draw_line((40, 40 + k * 10), (200, 40 + k * 10))

    # Page 3: Completely blank page (must NOT trigger OCR)
    d.new_page(width=595, height=842)
    d.save(str(src_pdf))
    d.close()

    with fitz.open(src_pdf) as probe:
        assert pe.pages_needing_ocr(probe, min_chars_per_page=40) == [1]
        assert pe.needs_ocr(probe, min_chars_per_page=40) is True

    captured_cmds: list[list[str]] = []

    def _fake_which(name: str):
        return "/usr/bin/ocrmypdf" if name == "ocrmypdf" else None

    def _fake_run(cmd, **_kwargs):
        captured_cmds.append(list(cmd))
        in_p = Path(cmd[-2])
        out_p = Path(cmd[-1])
        # Verify only the single vector page was passed for raster OCR
        with fitz.open(in_p) as sub_in:
            assert sub_in.page_count == 1
            assert abs(sub_in[0].rect.width - 595) < 1
        od = fitz.open()
        opg = od.new_page(width=595, height=842)
        opg.insert_text((42, 60), "Manut .Corr.-Mau func 900004593999 REGISTRO VETOR PAG2", fontsize=8.5)
        opg.insert_text((42, 75), "Data da abertura: 12.03.2026  Grupo de planejamento : 058 / AT00", fontsize=8.5)
        opg.insert_text((42, 90), "Posição funcional : BT-ST-SLM1-01-02-03", fontsize=8.5)
        od.save(str(out_p))
        od.close()
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(shutil, "which", _fake_which)
    monkeypatch.setattr(subprocess, "run", _fake_run)

    pe.run_ocr(src_pdf, dst_pdf, min_chars_per_page=40)
    assert len(captured_cmds) == 1
    assert "--force-ocr" in captured_cmds[0]
    assert "--skip-text" not in captured_cmds[0]

    res = pe.extract_pdf(dst_pdf)
    assert res.page_count == 3
    assert res.emitted_at == datetime(2026, 3, 13, 5, 44, 0)
    assert len(res.occurrences) == 2

    o1, o2 = res.occurrences
    assert o1.numero_nota == "900004593355"
    assert o1.numero_ordem == "900036237890"
    assert o1.grupo_planejamento == "049/AT00"
    assert o1.reportado_por_id == "STGEMT01"
    assert o1.especialidade == "MECANICA"
    assert o1.posicao_funcional == "BT-ST-BOF1-01-13-SM-10"
    assert o2.numero_nota == "900004593999"
    assert o2.start_page == 2


