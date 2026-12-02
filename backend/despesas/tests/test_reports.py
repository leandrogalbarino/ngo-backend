import csv
from decimal import Decimal
from io import BytesIO, StringIO

from django.urls import reverse
from entidades.models import UnidadeSIE
from openpyxl import load_workbook
from rest_framework.test import APIClient

from despesas import services
from despesas.models import Almoxarifado
from despesas.tests.helpers import BaseRazao


class ReportExportApiTests(BaseRazao):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(user=self.usuario)

    def export_file(self, endpoint, params):
        response = self.api.get(endpoint, params)
        self.assertEqual(
            response.status_code, 200, getattr(response, "data", response.content)
        )
        self.assertIn("attachment", response["Content-Disposition"])
        return response

    def test_transaction_csv_uses_existing_filters_and_detail_columns(self):
        services.creditar(
            self.centro,
            2026,
            self.custeio,
            125.5,
            self.usuario,
            justificativa="Crédito de custeio",
        )

        response = self.export_file(
            reverse("despesas:transacoes-exportar"),
            {"formato": "csv", "centro": self.centro.pk, "ano_fiscal": 2026},
        )

        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        rows = list(
            csv.reader(StringIO(response.content.decode("utf-8-sig")), delimiter=";")
        )
        self.assertEqual(
            rows[0][0:4], ["Data", "Montante (R$)", "Subunidade", "Operação"]
        )
        self.assertEqual(len(rows), 2)
        self.assertIn("Crédito de custeio", rows[1])
        self.assertIn("Custeio", rows[1])

        empty_response = self.export_file(
            reverse("despesas:transacoes-exportar"),
            {"formato": "csv", "centro": self.centro.pk, "ano_fiscal": 2025},
        )
        empty_rows = list(
            csv.reader(
                StringIO(empty_response.content.decode("utf-8-sig")), delimiter=";"
            )
        )
        self.assertEqual(len(empty_rows), 1)

    def test_transaction_xlsx_has_summary_and_detail_sheets(self):
        services.creditar(
            self.centro,
            2026,
            self.custeio,
            125.5,
            self.usuario,
            justificativa="Crédito de custeio",
        )

        response = self.export_file(
            reverse("despesas:transacoes-exportar"), {"formato": "xlsx"}
        )

        workbook = load_workbook(BytesIO(response.content))
        self.assertEqual(
            workbook.sheetnames, ["Extrato Simplificado", "Extrato Completo"]
        )
        self.assertEqual(workbook["Extrato Completo"]["A1"].value, "Extrato Completo")
        self.assertEqual(workbook["Extrato Completo"]["A4"].value, "Data")
        self.assertEqual(workbook["Extrato Completo"].freeze_panes, "A5")
        self.assertEqual(len(workbook["Extrato Completo"].tables), 1)
        detail = workbook["Extrato Completo"]
        self.assertEqual(detail["B5"].value, Decimal("125.50"))
        self.assertEqual(detail["H5"].value, "Crédito de custeio")

    def test_transaction_pdf_and_invalid_format(self):
        services.creditar(
            self.centro,
            2026,
            self.custeio,
            10,
            self.usuario,
            justificativa="Crédito de teste",
        )

        pdf_response = self.export_file(
            reverse("despesas:transacoes-exportar"), {"formato": "pdf"}
        )
        invalid = self.api.get(
            reverse("despesas:transacoes-exportar"), {"formato": "doc"}
        )

        self.assertEqual(pdf_response.status_code, 200)
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))
        self.assertEqual(invalid.status_code, 400)

    def test_almoxarifado_csv_exports_filtered_inventory(self):
        sie_unit = UnidadeSIE.objects.create(
            nome_unidade="Departamento",
            cod_estruturado="11.01",
            centro=self.centro,
            tipo_unidade=self.tipo_unidade,
            situacao_unidade=self.situacao,
        )
        Almoxarifado.objects.create(
            unidade_sie=sie_unit,
            saldo=Decimal("100.00"),
            vl_credito_atual=Decimal("150.00"),
            vl_credito_ant=Decimal("25.00"),
            vl_comprometido=Decimal("20.00"),
            vl_debito=Decimal("50.00"),
            vl_transferido_db=Decimal("5.00"),
            vl_transferido_cr=Decimal("10.00"),
            cod_estruturado="11.01.01",
            nome_unidade="Departamento",
            descr_cc="Centro de custo",
            id_almox=7,
            nome_almox="Almox Central",
        )

        response = self.export_file(
            reverse("despesas:almoxarifados-exportar"),
            {"formato": "csv", "id_almox": 7},
        )

        rows = list(
            csv.reader(StringIO(response.content.decode("utf-8-sig")), delimiter=";")
        )
        self.assertIn("Saldo (R$)", rows[0])
        self.assertEqual(len(rows), 2)
        self.assertIn("Almox Central", rows[1])
        self.assertIn("100.00", rows[1])

        workbook_response = self.export_file(
            reverse("despesas:almoxarifados-exportar"), {"formato": "xlsx"}
        )
        workbook = load_workbook(BytesIO(workbook_response.content))
        self.assertEqual(
            workbook["Almoxarifados"]["C5"].value,
            "Almox Central",
        )

        pdf_response = self.export_file(
            reverse("despesas:almoxarifados-exportar"), {"formato": "pdf"}
        )
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))

        empty_response = self.export_file(
            reverse("despesas:almoxarifados-exportar"),
            {"formato": "csv", "id_almox": 999},
        )
        empty_rows = list(
            csv.reader(
                StringIO(empty_response.content.decode("utf-8-sig")), delimiter=";"
            )
        )
        self.assertEqual(len(empty_rows), 1)

    def test_report_endpoints_require_authentication(self):
        unauthenticated = APIClient()

        responses = [
            unauthenticated.get(reverse("despesas:transacoes-exportar")),
            unauthenticated.get(reverse("despesas:almoxarifados-exportar")),
        ]

        self.assertEqual([response.status_code for response in responses], [401, 401])
