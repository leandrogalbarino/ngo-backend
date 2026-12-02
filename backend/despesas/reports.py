import csv
import html
from collections import defaultdict
from decimal import Decimal
from io import BytesIO, StringIO

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError

REPORT_FORMATS = {"csv", "xlsx", "pdf"}


def _generated_at():
    value = timezone.now()
    return timezone.localtime(value) if timezone.is_aware(value) else value


def _cell_text(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return str(value)


def _spreadsheet_safe(value):
    value = _cell_text(value)
    if value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _csv_response(filename, headers, rows):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(headers)
    for row in rows:
        writer.writerow(
            _spreadsheet_safe(value) if isinstance(value, str) else _cell_text(value)
            for value in row
        )
    response = HttpResponse(
        buffer.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8"
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    return response


def _xlsx_response(filename, sheets):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    workbook.remove(workbook.active)
    for sheet_name, headers, rows, money_columns in sheets:
        worksheet = workbook.create_sheet(sheet_name[:31])
        column_count = len(headers)
        worksheet.merge_cells(
            start_row=1, start_column=1, end_row=1, end_column=column_count
        )
        title = worksheet.cell(row=1, column=1, value=sheet_name)
        title.font = Font(bold=True, color="FFFFFF", size=15)
        title.fill = PatternFill("solid", fgColor="17365D")
        title.alignment = Alignment(vertical="center")
        worksheet.merge_cells(
            start_row=2, start_column=1, end_row=2, end_column=column_count
        )
        subtitle = worksheet.cell(
            row=2,
            column=1,
            value=f"Gerado em {_generated_at().strftime('%d/%m/%Y %H:%M')} "
            f"| {len(rows)} registro(s)",
        )
        subtitle.font = Font(italic=True, color="666666", size=9)
        subtitle.alignment = Alignment(vertical="center")

        header_row = 4
        for column_index, header in enumerate(headers, 1):
            worksheet.cell(row=header_row, column=column_index, value=header)
        for cell in worksheet[header_row]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="244062")
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        for row_index, row in enumerate(rows, header_row + 1):
            for column_index, value in enumerate(row, 1):
                worksheet.cell(
                    row=row_index,
                    column=column_index,
                    value=(
                        _spreadsheet_safe(value) if isinstance(value, str) else value
                    ),
                )
        last_row = header_row + len(rows)
        table_ref = f"A{header_row}:{get_column_letter(column_count)}{last_row}"
        if rows:
            from openpyxl.worksheet.table import Table, TableStyleInfo

            table = Table(
                displayName=f"Report{len(workbook.worksheets)}",
                ref=table_ref,
            )
            table.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium2",
                showFirstColumn=False,
                showLastColumn=False,
                showRowStripes=True,
                showColumnStripes=False,
            )
            worksheet.add_table(table)
        for column in money_columns:
            for cell in worksheet.iter_cols(
                min_col=column,
                max_col=column,
                min_row=header_row + 1,
                max_row=last_row,
            ):
                for value in cell:
                    value.number_format = "#,##0.00;[Red]-#,##0.00"
                    value.alignment = Alignment(horizontal="right")
        worksheet.freeze_panes = f"A{header_row + 1}"
        if not rows:
            worksheet.auto_filter.ref = table_ref
        for column_index, header in enumerate(headers, 1):
            values = [str(header)] + [
                _cell_text(row[column_index - 1]) for row in rows[:200]
            ]
            worksheet.column_dimensions[get_column_letter(column_index)].width = min(
                max(max(map(len, values), default=10) + 2, 12), 42
            )
        worksheet.row_dimensions[1].height = 28
        worksheet.row_dimensions[2].height = 20
        worksheet.row_dimensions[header_row].height = 32
        for row_index in range(header_row + 1, last_row + 1):
            worksheet.row_dimensions[row_index].height = 30
            for cell in worksheet[row_index]:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = Border(bottom=Side(style="hair", color="D9E2F3"))
        worksheet.sheet_view.showGridLines = False
        worksheet.sheet_properties.pageSetUpPr.fitToPage = True
        worksheet.page_setup.fitToWidth = 1
        worksheet.page_setup.fitToHeight = 0
        worksheet.page_setup.orientation = "landscape"
        worksheet.print_title_rows = f"{header_row}:{header_row}"

    buffer = BytesIO()
    workbook.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
    return response


def _pdf_response(filename, title, sheets):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A3),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=10 * mm,
        bottomMargin=15 * mm,
        title=title,
    )
    styles = getSampleStyleSheet()
    heading = ParagraphStyle(
        "ReportTitle", parent=styles["Title"], alignment=TA_CENTER, fontSize=14
    )
    cell_style = ParagraphStyle(
        "TableCell", parent=styles["BodyText"], fontSize=8, leading=10, spaceAfter=0
    )
    header_style = ParagraphStyle(
        "TableHeader",
        parent=cell_style,
        textColor=colors.white,
        fontName="Helvetica-Bold",
        alignment=TA_CENTER,
    )
    generated_at = _generated_at()
    elements = [
        Paragraph(html.escape(title), heading),
        Paragraph(
            "Gerado em " + generated_at.strftime("%d/%m/%Y %H:%M"), styles["Normal"]
        ),
        Spacer(1, 5 * mm),
    ]

    for sheet_index, (sheet_name, headers, rows, _) in enumerate(sheets):
        if sheet_index:
            elements.append(PageBreak())
        elements.append(Paragraph(html.escape(sheet_name), styles["Heading2"]))
        elements.append(Spacer(1, 2 * mm))
        if not rows:
            elements.append(Paragraph("Nenhum registro encontrado.", styles["Normal"]))
            continue
        data = [
            [
                Paragraph(html.escape(_cell_text(value)), header_style)
                for value in headers
            ]
        ]
        data.extend(
            [Paragraph(html.escape(_cell_text(value)), cell_style) for value in row]
            for row in rows
        )
        available_width = landscape(A3)[0] - 24 * mm
        if sheet_name == "Extrato Completo":
            weights = [10, 9, 20, 15, 13, 19, 9, 44, 27, 16, 15, 14, 20]
        elif sheet_name == "Almoxarifados":
            weights = [23, 16, 16, 29, 12, 14, 14, 14, 12, 17, 17]
        else:
            weights = [max(min(len(str(header)), 24), 10) for header in headers]
        if len(weights) != len(headers):
            weights = [max(min(len(str(header)), 24), 10) for header in headers]
        total_weight = sum(weights) or 1
        table = Table(
            data,
            colWidths=[available_width * weight / total_weight for weight in weights],
            repeatRows=1,
            hAlign="LEFT",
        )
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#244062")),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#B7C9D6")),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor("#17365D")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#F2F5F8")],
                    ),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        elements.append(table)

    def draw_page(canvas, doc):
        canvas.saveState()
        page_width, _ = landscape(A3)
        canvas.setStrokeColor(colors.HexColor("#D9E2F3"))
        canvas.line(12 * mm, 10 * mm, page_width - 12 * mm, 10 * mm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawString(12 * mm, 6 * mm, title)
        canvas.drawRightString(page_width - 12 * mm, 6 * mm, f"Página {doc.page}")
        canvas.restoreState()

    document.build(elements, onFirstPage=draw_page, onLaterPages=draw_page)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
    return response


def export_report(request, filename, title, sheets):
    file_format = request.query_params.get("formato", "xlsx").lower()
    if file_format not in REPORT_FORMATS:
        raise ValidationError(
            {"formato": "Formato inválido. Escolha csv, xlsx ou pdf."}
        )
    if file_format == "csv":
        sheet = next(
            (item for item in sheets if item[0] == "Extrato Completo"), sheets[0]
        )
        _, headers, rows, _ = sheet
        file_response = _csv_response(filename, headers, rows)
    elif file_format == "xlsx":
        return _xlsx_response(filename, sheets)
    else:
        return _pdf_response(filename, title, sheets)

    return file_response


def transaction_report_sheets(transactions, lancamentos):
    headers = [
        "Data",
        "Montante (R$)",
        "Subunidade",
        "Operação",
        "Natureza",
        "Finalidade",
        "Fluxo",
        "Descrição",
        "Documentos",
        "Lista SIAFI",
        "Empenho",
        "Número PEN",
        "Beneficiário",
    ]
    transaction_by_id = {transaction.pk: transaction for transaction in transactions}
    detail_rows = []
    summary = defaultdict(lambda: defaultdict(Decimal))
    for lancamento in lancamentos:
        transacao = transaction_by_id[lancamento.transacao_id]
        documents = "; ".join(
            f"{documento.tipo_documento.nome}: {documento.valor}"
            for documento in transacao.documentos.all()
        )
        lista = getattr(transacao, "lista_siafi", None)
        unidade = lancamento.unidade.nome_unidade if lancamento.unidade_id else ""
        finalidade = (
            lancamento.finalidade.nome
            if lancamento.finalidade_id
            else (lancamento.empenho.finalidade.nome if lancamento.empenho_id else "")
        )
        natureza = lancamento.natureza.nome
        detalhe = [
            transacao.data,
            lancamento.montante,
            unidade,
            transacao.get_operacao_display(),
            natureza,
            finalidade,
            "Crédito" if lancamento.montante >= 0 else "Débito",
            transacao.justificativa,
            documents,
            lista.numero_siafi if lista else "",
            (str(lancamento.empenho) if lancamento.empenho_id else ""),
            lancamento.empenho.numero_pen if lancamento.empenho_id else "",
            str(transacao.beneficiario) if transacao.beneficiario_id else "",
        ]
        detail_rows.append(detalhe)
        summary[(unidade, finalidade)][natureza] += lancamento.montante

    natures = sorted({natureza for amounts in summary.values() for natureza in amounts})
    summary_headers = ["Subunidade", "Finalidade", *natures, "Total geral"]
    summary_rows = []
    for (unidade, finalidade), amounts in sorted(summary.items()):
        total = sum(amounts.values(), Decimal("0.00"))
        summary_rows.append(
            [unidade, finalidade]
            + [amounts.get(natureza, Decimal("0.00")) for natureza in natures]
            + [total]
        )
    if summary_rows:
        totals_by_nature = {
            natureza: sum(
                (
                    amounts.get(natureza, Decimal("0.00"))
                    for amounts in summary.values()
                ),
                Decimal("0.00"),
            )
            for natureza in natures
        }
        summary_rows.append(
            ["Total geral", ""]
            + [totals_by_nature[natureza] for natureza in natures]
            + [sum(totals_by_nature.values(), Decimal("0.00"))]
        )

    return [
        (
            "Extrato Simplificado",
            summary_headers,
            summary_rows,
            list(range(3, len(summary_headers) + 1)),
        ),
        ("Extrato Completo", headers, detail_rows, [2]),
    ]


def almoxarifado_report_sheet(almoxarifados):
    headers = [
        "Unidade",
        "Código estruturado",
        "Almoxarifado",
        "Descrição do centro de custo",
        "Saldo (R$)",
        "Crédito atual (R$)",
        "Crédito anterior (R$)",
        "Comprometido (R$)",
        "Débito (R$)",
        "Transferido débito (R$)",
        "Transferido crédito (R$)",
    ]
    rows = [
        [
            almox.nome_unidade,
            almox.cod_estruturado,
            almox.nome_almox,
            almox.descr_cc,
            almox.saldo,
            almox.vl_credito_atual,
            almox.vl_credito_ant,
            almox.vl_comprometido,
            almox.vl_debito,
            almox.vl_transferido_db,
            almox.vl_transferido_cr,
        ]
        for almox in almoxarifados
    ]
    return [("Almoxarifados", headers, rows, list(range(5, 12)))]
