import datetime as dt
from decimal import Decimal

from django.urls import reverse
from rest_framework.test import APIClient

from despesas import services
from despesas.services import SaldoInsuficiente, TRANSPORTAR, DestinoSaldo
from despesas.models import (
    ListaSIAFI,
    ParcelaBolsa,
    Transacao,
    VinculoBolsa,
)
from despesas.tests.helpers import BaseRazao


class TransactionApiTests(BaseRazao):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(user=self.usuario)

    def test_create_credit_returns_transaction_and_ledger_lines(self):
        response = self.api.post(
            reverse("despesas:transacoes-list"),
            {
                "operacao": "credito",
                "id_centro": self.centro.pk,
                "ano_fiscal": 2026,
                "id_natureza": self.custeio.pk,
                "montante": "500.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["operacao"], Transacao.Operacao.CREDITO)
        self.assertEqual(response.data["id_usuario"], self.usuario.pk)
        self.assertEqual(len(response.data["lancamentos"]), 1)
        self.assertEqual(response.data["lancamentos"][0]["id_centro"], self.centro.pk)
        self.assertEqual(response.data["lancamentos"][0]["montante"], "500.00")

    def test_unit_and_center_balance_endpoints_separate_distribution_and_transfer(self):
        self.creditar(300)
        self.distribuir(self.A, 200)
        services.transferir_entre_unidades(
            self.centro,
            2026,
            self.custeio,
            self.A,
            self.B,
            50,
            self.usuario,
        )

        units = self.api.get(reverse("despesas:unidades-list"), {"ano_fiscal": 2026})
        self.assertEqual(units.status_code, 200, units.data)
        unit_rows = units.data["data"] if isinstance(units.data, dict) else units.data
        by_id = {row["id_unidade_interna"]: row for row in unit_rows}
        a_balance = next(
            item
            for item in by_id[self.A.pk]["saldos"]
            if item["id_natureza"] == self.custeio.pk
        )
        b_balance = next(
            item
            for item in by_id[self.B.pk]["saldos"]
            if item["id_natureza"] == self.custeio.pk
        )
        self.assertEqual(a_balance["entrada"], "200.00")
        self.assertEqual(a_balance["recebido"], "0.00")
        self.assertEqual(a_balance["transferido"], "50.00")
        self.assertEqual(a_balance["saldo"], "150.00")
        self.assertEqual(b_balance["entrada"], "0.00")
        self.assertEqual(b_balance["recebido"], "50.00")
        self.assertEqual(b_balance["transferido"], "0.00")
        self.assertEqual(b_balance["saldo"], "50.00")

        centers = self.api.get(reverse("despesas:centros-list"), {"ano_fiscal": 2026})
        self.assertEqual(centers.status_code, 200, centers.data)
        center_rows = (
            centers.data["data"] if isinstance(centers.data, dict) else centers.data
        )
        center_balance = next(
            item
            for item in center_rows[0]["saldos"]
            if item["id_natureza"] == self.custeio.pk
        )
        self.assertEqual(center_balance["orcamento"], "300.00")
        self.assertEqual(center_balance["gasto"], "200.00")
        self.assertEqual(center_balance["saldo"], "100.00")
        self.assertEqual(center_balance["distribuido_unidades"], "200.00")
        self.assertEqual(center_balance["nao_distribuido_unidades"], "100.00")

    def test_center_balance_metrics_are_reported_per_natureza(self):
        self.creditar(300)
        empenho_custeio = self.novo_empenho("001", self.bolsa2a)
        services.reforcar_empenho(empenho_custeio, 150, self.usuario)
        self.distribuir(self.A, 100)
        services.transferir_entre_unidades(
            self.centro,
            2026,
            self.custeio,
            self.A,
            self.B,
            20,
            self.usuario,
        )
        services.registrar_despesa(
            empenho_custeio,
            self.A,
            self.bolsa2a,
            50,
            self.usuario,
        )
        empenho_capital = self.novo_empenho("002", self.obra)
        services.converter_natureza(
            empenho_custeio,
            empenho_capital,
            20,
            self.usuario,
        )

        response = self.api.get(
            reverse("despesas:centros-list"),
            {"ano_fiscal": 2026},
        )
        self.assertEqual(response.status_code, 200, response.data)
        center_rows = response.data["data"] if isinstance(response.data, dict) else response.data
        by_natureza = {
            row["id_natureza"]: row
            for row in center_rows[0]["saldos"]
        }

        custeio = by_natureza[self.custeio.pk]
        self.assertEqual(custeio["orcamento"], "300.00")
        self.assertEqual(custeio["gasto"], "70.00")
        self.assertEqual(custeio["empenhado"], "130.00")
        self.assertEqual(custeio["saldo"], "230.00")
        self.assertEqual(custeio["saldo_projetado"], "230.00")
        self.assertEqual(custeio["nao_empenhado"], "150.00")
        self.assertEqual(
            Decimal(custeio["saldo_projetado"]),
            Decimal(custeio["orcamento"])
            - Decimal(custeio["gasto"])
            - Decimal(custeio["gastos_previstos"]),
        )
        self.assertEqual(custeio["distribuido_unidades"], "100.00")
        self.assertEqual(custeio["nao_distribuido_unidades"], "200.00")
        self.assertEqual(
            Decimal(custeio["distribuido_unidades"])
            + Decimal(custeio["nao_distribuido_unidades"]),
            Decimal(custeio["orcamento"]),
        )
        self.assertNotIn("livre", custeio)
        self.assertNotIn("distribuido", custeio)
        self.assertNotIn("nao_distribuido", custeio)

        capital = by_natureza[self.capital.pk]
        self.assertEqual(capital["orcamento"], "20.00")
        self.assertEqual(capital["gasto"], "0.00")
        self.assertEqual(capital["empenhado"], "20.00")
        self.assertEqual(capital["saldo"], "20.00")
        self.assertEqual(capital["saldo_projetado"], "20.00")
        self.assertEqual(capital["distribuido_unidades"], "0.00")
        self.assertEqual(capital["nao_distribuido_unidades"], "20.00")

    def test_saldo_projetado_subtracts_paid_and_unpaid_scholarship_expenses(self):
        self.creditar(6500)
        empenho = self.novo_empenho("001", self.bolsa2a)
        services.reforcar_empenho(empenho, 5100, self.usuario)
        self.distribuir(self.A, 5100)
        vinculo = VinculoBolsa.objects.create(
            bolsista=self.bolsista(),
            unidade=self.A,
            finalidade=self.bolsa2a,
            valor_mensal=Decimal("5000"),
            inicio=dt.date(2026, 7, 1),
            fim=dt.date(2026, 8, 1),
        )
        parcela_paga, parcela_prevista = services.gerar_parcelas(vinculo)
        services.alocar_parcela(parcela_paga, empenho)
        lista = services.criar_lista(self.centro, parcela_paga.competencia)
        services.incluir_parcelas(lista, [parcela_paga])
        services.pagar_lista(lista, self.usuario, "2026LS000123")

        with self.assertRaises(SaldoInsuficiente):
            services.alocar_parcela(parcela_prevista, empenho)
        parcela_prevista.refresh_from_db()
        self.assertEqual(parcela_prevista.status, ParcelaBolsa.Status.PREVISTA)

        response = self.api.get(
            reverse("despesas:centros-list"),
            {"ano_fiscal": 2026},
        )

        self.assertEqual(response.status_code, 200, response.data)
        center_rows = response.data["data"] if isinstance(response.data, dict) else response.data
        custeio = next(
            saldo
            for saldo in center_rows[0]["saldos"]
            if saldo["id_natureza"] == self.custeio.pk
        )
        self.assertEqual(custeio["orcamento"], "6500.00")
        self.assertEqual(custeio["gasto"], "5000.00")
        self.assertEqual(custeio["saldo"], "1500.00")
        self.assertEqual(custeio["empenhado"], "5100.00")
        self.assertEqual(custeio["gastos_previstos"], "5000.00")
        self.assertEqual(custeio["saldo_projetado"], "-3500.00")
        self.assertEqual(
            Decimal(custeio["saldo_projetado"]),
            Decimal(custeio["orcamento"])
            - Decimal(custeio["gasto"])
            - Decimal(custeio["gastos_previstos"]),
        )
        self.assertEqual(custeio["nao_empenhado"], "1400.00")

    def test_center_metrics_count_fiscal_year_transport(self):
        self.creditar(100)
        empenho_atual = self.novo_empenho("001", self.bolsa2a)
        services.reforcar_empenho(empenho_atual, 100, self.usuario)
        empenho_seguinte = self.novo_empenho(
            "001",
            self.bolsa2a,
            ano=2027,
            empenho_origem=empenho_atual,
        )
        services.fechar_exercicio(
            self.centro,
            2026,
            self.usuario,
            [
                DestinoSaldo(
                    TRANSPORTAR,
                    Decimal("100"),
                    empenho=empenho_atual,
                    novo_empenho=empenho_seguinte,
                )
            ],
        )

        centers = self.api.get(reverse("despesas:centros-list"), {"ano_fiscal": 2026})
        self.assertEqual(centers.status_code, 200, centers.data)
        center_rows = (
            centers.data["data"] if isinstance(centers.data, dict) else centers.data
        )
        outgoing = next(
            item
            for item in center_rows[0]["saldos"]
            if item["id_natureza"] == self.custeio.pk
        )
        self.assertEqual(outgoing["orcamento"], "100.00")
        self.assertEqual(outgoing["gasto"], "100.00")
        self.assertEqual(outgoing["saldo"], "0.00")

        centers = self.api.get(reverse("despesas:centros-list"), {"ano_fiscal": 2027})
        self.assertEqual(centers.status_code, 200, centers.data)
        center_rows = (
            centers.data["data"] if isinstance(centers.data, dict) else centers.data
        )
        incoming = next(
            item
            for item in center_rows[0]["saldos"]
            if item["id_natureza"] == self.custeio.pk
        )
        self.assertEqual(incoming["orcamento"], "100.00")
        self.assertEqual(incoming["gasto"], "0.00")
        self.assertEqual(incoming["saldo"], "100.00")

    def test_balance_endpoints_require_fiscal_year(self):
        response = self.api.get(reverse("despesas:unidades-list"))
        self.assertEqual(response.status_code, 400)

    def test_balance_endpoints_filter_by_minimum_balance(self):
        self.creditar(300)
        self.distribuir(self.A, 200)

        units = self.api.get(
            reverse("despesas:unidades-list"),
            {"ano_fiscal": 2026, "saldo_minimo": "150.00"},
        )
        self.assertEqual(units.status_code, 200, units.data)
        unit_rows = units.data["data"] if isinstance(units.data, dict) else units.data
        self.assertEqual(
            [row["id_unidade_interna"] for row in unit_rows],
            [self.A.pk],
        )

        centers = self.api.get(
            reverse("despesas:centros-list"),
            {"ano_fiscal": 2026, "saldo_minimo": "250.00"},
        )
        self.assertEqual(centers.status_code, 200, centers.data)
        center_rows = (
            centers.data["data"] if isinstance(centers.data, dict) else centers.data
        )
        self.assertEqual(
            [row["id_centro_interno"] for row in center_rows],
            [self.centro.pk],
        )

    def test_invalid_operation_does_not_create_transaction(self):
        for operacao in ("not-supported", "debito_administrativo"):
            response = self.api.post(
                reverse("despesas:transacoes-list"),
                {"operacao": operacao},
                format="json",
            )
            self.assertEqual(response.status_code, 400)
        self.assertEqual(Transacao.objects.count(), 0)

    def test_transaction_operation_required_fields_use_public_names(self):
        response = self.api.post(
            reverse("despesas:transacoes-list"),
            {
                "operacao": "distribuicao",
                "id_centro": self.centro.pk,
                "ano_fiscal": 2026,
                "id_natureza": self.custeio.pk,
                "montante": "50.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("id_unidade", response.data)
        self.assertNotIn("unidade", response.data)

    def test_create_transfer_between_units(self):
        self.creditar(300)
        self.distribuir(self.A, 200)
        response = self.api.post(
            reverse("despesas:transacoes-list"),
            {
                "operacao": "transferencia",
                "id_centro": self.centro.pk,
                "ano_fiscal": 2026,
                "id_natureza": self.custeio.pk,
                "id_unidade_origem": self.A.pk,
                "id_unidade_destino": self.B.pk,
                "montante": "75.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["operacao"], Transacao.Operacao.TRANSFERENCIA)
        self.assertEqual(len(response.data["lancamentos"]), 2)
        self.assertEqual(
            [row["tipo_movimento"] for row in response.data["lancamentos"]],
            ["Transferência voluntária", "Transferência voluntária"],
        )
        self.assertEqual(
            [row["montante"] for row in response.data["lancamentos"]],
            ["-75.00", "75.00"],
        )

    def test_create_involuntary_transfer_between_units(self):
        self.creditar(300)
        self.distribuir(self.A, 200)
        response = self.api.post(
            reverse("despesas:transacoes-list"),
            {
                "operacao": "transferencia",
                "id_centro": self.centro.pk,
                "ano_fiscal": 2026,
                "id_natureza": self.custeio.pk,
                "id_unidade_origem": self.A.pk,
                "id_unidade_destino": self.B.pk,
                "montante": "75.00",
                "involuntaria": True,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            [row["tipo_movimento"] for row in response.data["lancamentos"]],
            ["Transferência involuntária", "Transferência involuntária"],
        )

    def test_create_expense_with_unit_uses_payment(self):
        empenho = self.novo_empenho("001", self.bolsa2a)
        self.creditar(500)
        services.reforcar_empenho(empenho, 500, self.usuario)
        self.distribuir(self.A, 200)
        response = self.api.post(
            reverse("despesas:transacoes-list"),
            {
                "operacao": "despesa",
                "id_empenho": empenho.pk,
                "id_finalidade": self.bolsa2a.pk,
                "id_unidade": self.A.pk,
                "montante": "50.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["operacao"], Transacao.Operacao.DESPESA)
        self.assertEqual(response.data["lancamentos"][0]["tipo_movimento"], "Pagamento")

    def test_create_expense_requires_unit(self):
        response = self.api.post(
            reverse("despesas:transacoes-list"),
            {
                "operacao": "despesa",
                "id_empenho": self.novo_empenho("001", self.bolsa2a).pk,
                "id_finalidade": self.bolsa2a.pk,
                "montante": "50.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("id_unidade", response.data)
        self.assertNotIn("unidade", response.data)
        self.assertEqual(Transacao.objects.count(), 0)

    def test_create_empenho_annulment(self):
        empenho = self.novo_empenho("001", self.bolsa2a)
        self.creditar(500)
        services.reforcar_empenho(empenho, 500, self.usuario)
        response = self.api.post(
            reverse("despesas:transacoes-list"),
            {
                "operacao": "anulacao",
                "id_empenho": empenho.pk,
                "montante": "125.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["operacao"], Transacao.Operacao.ANULACAO)
        self.assertEqual(response.data["lancamentos"][0]["tipo_movimento"], "Anulação")
        self.assertEqual(response.data["lancamentos"][0]["montante"], "-125.00")

    def test_correcting_an_expense_creates_a_new_transaction(self):
        empenho = self.novo_empenho("001", self.bolsa2a)
        self.creditar(500)
        services.reforcar_empenho(empenho, 500, self.usuario)
        original = services.registrar_despesa(
            empenho, None, self.bolsa2a, 100, self.usuario
        )

        response = self.api.post(
            f"/despesas/transacoes/{original.pk}/corrigir/",
            {
                "justificativa": "Ajuste do valor",
                "linhas": [
                    {
                        "tipo": "pagamento",
                        "centro": self.centro.pk,
                        "ano_fiscal": 2026,
                        "natureza": self.custeio.pk,
                        "montante": "-90.00",
                        "empenho": empenho.pk,
                        "finalidade": self.bolsa2a.pk,
                    }
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["id_transacao_corrigida"], original.pk)
        self.assertEqual(len(response.data["lancamentos"]), 2)
        original.refresh_from_db()
        self.assertEqual(
            original.correcoes.get().lancamentos_vigentes().get().montante,
            Decimal("-90.00"),
        )

    def test_create_vinculo_generate_allocate_and_cancel_parcela(self):
        bolsista = self.bolsista()
        response = self.api.post(
            reverse("despesas:vinculos-bolsa-list"),
            {
                "id_bolsista": bolsista.pk,
                "id_unidade": self.A.pk,
                "id_finalidade": self.bolsa2a.pk,
                "valor_mensal": "100.00",
                "inicio": "2026-07-14",
                "fim": "2026-08-31",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        vinculo = VinculoBolsa.objects.get(pk=response.data["id_vinculo_bolsa"])
        generated = self.api.post(
            reverse(
                "despesas:vinculos-bolsa-gerar-parcelas",
                args=[vinculo.pk],
            ),
            {},
            format="json",
        )
        self.assertEqual(generated.status_code, 201, generated.data)
        self.assertEqual(
            [row["competencia"] for row in generated.data],
            ["2026-07-01", "2026-08-01"],
        )
        repeated = self.api.post(
            reverse("despesas:vinculos-bolsa-gerar-parcelas", args=[vinculo.pk]),
            {},
            format="json",
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.data, [])

        self.creditar(200)
        self.distribuir(self.A, 200)
        parcela_id = generated.data[0]["id_parcela_bolsa"]
        allocated = self.api.post(
            reverse("despesas:parcelas-bolsa-alocar", args=[parcela_id]),
            {},
            format="json",
        )
        self.assertEqual(allocated.status_code, 200, allocated.data)
        self.assertEqual(allocated.data["status"], ParcelaBolsa.Status.ALOCADA)
        cancelled = self.api.post(
            reverse("despesas:parcelas-bolsa-cancelar", args=[parcela_id]),
            {},
            format="json",
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        self.assertEqual(cancelled.data["status"], ParcelaBolsa.Status.CANCELADA)

    def test_invalid_vinculo_is_rejected_without_database_error(self):
        bolsista = self.bolsista()
        response = self.api.post(
            reverse("despesas:vinculos-bolsa-list"),
            {
                "bolsista": bolsista.pk,
                "unidade": self.A.pk,
                "finalidade": self.bolsa2a.pk,
                "valor_mensal": "0.00",
                "inicio": "2026-08-01",
                "fim": "2026-07-01",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(VinculoBolsa.objects.count(), 0)

    def test_document_validation_error_keeps_document_field_path(self):
        empenho = self.novo_empenho("001", self.passagens)
        response = self.api.post(
            reverse("despesas:transacoes-list"),
            {
                "operacao": "despesa",
                "id_empenho": empenho.pk,
                "id_finalidade": self.passagens.pk,
                "id_unidade": self.A.pk,
                "montante": "10.00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("documentos", response.data)
        self.assertIn("id_tipo_documento", response.data["documentos"][0])
        self.assertNotIn("detail", response.data)

    def test_create_and_pay_siafi_list_through_api(self):
        bolsista = self.bolsista()
        vinculo = VinculoBolsa.objects.create(
            bolsista=bolsista,
            unidade=self.A,
            finalidade=self.bolsa2a,
            valor_mensal=Decimal("100"),
            inicio=dt.date(2026, 7, 1),
            fim=dt.date(2026, 7, 31),
        )
        parcela = services.gerar_parcelas(vinculo)[0]
        empenho = self.novo_empenho("001", self.bolsa2a)
        empenho_adicional = self.novo_empenho("002", self.bolsa2a)
        self.creditar(200)
        services.reforcar_empenho(empenho, 60, self.usuario)
        services.reforcar_empenho(empenho_adicional, 40, self.usuario)
        self.distribuir(self.A, 100)
        services.alocar_parcela(parcela, empenho)

        created = self.api.post(
            reverse("despesas:listas-siafi-list"),
            {"centro": self.centro.pk, "competencia": "2026-07-21"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        lista_id = created.data["id_lista_siafi"]
        self.assertEqual(created.data["competencia"], "2026-07-01")

        included = self.api.post(
            reverse("despesas:listas-siafi-incluir-parcelas", args=[lista_id]),
            {"parcelas": [parcela.pk]},
            format="json",
        )
        self.assertEqual(included.status_code, 201, included.data)
        self.assertEqual(len(included.data["parcelas"]), 1)
        self.assertEqual(included.data["total"], "100.00")

        paid = self.api.post(
            reverse("despesas:listas-siafi-pagar", args=[lista_id]),
            {
                "numero_siafi": "2026LS000123",
                "divisoes": [
                    {
                        "parcela": included.data["parcelas"][0]["id_parcela_bolsa"],
                        "partes": [
                            {"empenho": empenho.pk, "valor": "60.00"},
                            {"empenho": empenho_adicional.pk, "valor": "40.00"},
                        ],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(paid.status_code, 201, paid.data)
        self.assertEqual(paid.data["operacao"], Transacao.Operacao.LISTA_SIAFI)
        lista = ListaSIAFI.objects.get(pk=lista_id)
        self.assertEqual(lista.status, ListaSIAFI.Status.PAGA)
        self.assertEqual(empenho.saldo, Decimal("0"))
        self.assertEqual(empenho_adicional.saldo, Decimal("0"))
        parcela.refresh_from_db()
        self.assertEqual(parcela.status, ParcelaBolsa.Status.PAGA)

    def test_siafi_errors_identify_parcela_and_empenho_fields(self):
        bolsista = self.bolsista()
        vinculo = VinculoBolsa.objects.create(
            bolsista=bolsista,
            unidade=self.A,
            finalidade=self.bolsa2a,
            valor_mensal=Decimal("100"),
            inicio=dt.date(2026, 7, 1),
            fim=dt.date(2026, 7, 31),
        )
        parcela = services.gerar_parcelas(vinculo)[0]
        lista = services.criar_lista(self.centro, parcela.competencia)

        rejected = self.api.post(
            reverse("despesas:listas-siafi-incluir-parcelas", args=[lista.pk]),
            {"parcelas": [parcela.pk]},
            format="json",
        )
        self.assertEqual(rejected.status_code, 400, rejected.data)
        self.assertIn("parcelas", rejected.data)
        self.assertIsInstance(rejected.data["parcelas"], list)
        self.assertNotIn("detail", rejected.data)
        self.assertIn(str(parcela.pk), str(rejected.data["parcelas"]))
        rejection_message = str(rejected.data["parcelas"])
        self.assertNotIn("id_parcela_bolsa", rejection_message)
        self.assertNotIn("/despesas/", rejection_message)
        self.assertNotIn("enviando", rejection_message)

        self.creditar(100)
        self.distribuir(self.A, 100)
        services.alocar_parcela(parcela)
        included = self.api.post(
            reverse("despesas:listas-siafi-incluir-parcelas", args=[lista.pk]),
            {"parcelas": [parcela.pk]},
            format="json",
        )
        self.assertEqual(included.status_code, 201, included.data)

        paid = self.api.post(
            reverse("despesas:listas-siafi-pagar", args=[lista.pk]),
            {"numero_siafi": "2026LS000123"},
            format="json",
        )
        self.assertEqual(paid.status_code, 400, paid.data)
        self.assertIn("divisoes", paid.data)
        self.assertNotIn("detail", paid.data)
        self.assertIn(str(parcela.pk), str(paid.data["divisoes"]))
        payment_message = str(paid.data["divisoes"])
        self.assertIn("não possui empenho definido para pagamento", payment_message)
        self.assertNotIn("Informe", payment_message)
        self.assertNotIn("campo", payment_message)

    def test_removing_draft_list_item_does_not_cancel_allocation(self):
        bolsista = self.bolsista()
        vinculo = VinculoBolsa.objects.create(
            bolsista=bolsista,
            unidade=self.A,
            finalidade=self.bolsa2a,
            valor_mensal=Decimal("100"),
            inicio=dt.date(2026, 7, 1),
            fim=dt.date(2026, 7, 31),
        )
        parcela = services.gerar_parcelas(vinculo)[0]
        self.creditar(100)
        self.distribuir(self.A, 100)
        services.alocar_parcela(parcela)

        lista_response = self.api.post(
            reverse("despesas:listas-siafi-list"),
            {"centro": self.centro.pk, "competencia": "2026-07-01"},
            format="json",
        )
        self.assertEqual(lista_response.status_code, 201, lista_response.data)
        lista_id = lista_response.data["id_lista_siafi"]
        included = self.api.post(
            reverse("despesas:listas-siafi-incluir-parcelas", args=[lista_id]),
            {"parcelas": [parcela.pk]},
            format="json",
        )
        self.assertEqual(included.status_code, 201, included.data)
        parcela_id = included.data["parcelas"][0]["id_parcela_bolsa"]

        removed = self.api.delete(
            reverse(
                "despesas:listas-siafi-remover-parcela",
                args=[lista_id, parcela_id],
            )
        )
        self.assertEqual(removed.status_code, 204)
        parcela.refresh_from_db()
        self.assertEqual(parcela.status, ParcelaBolsa.Status.ALOCADA)
        self.assertIsNone(parcela.lista_id)

    def test_exercise_pending_close_and_reopen_endpoints(self):
        self.creditar(100)
        pending_url = reverse("despesas:exercicios-pendencias")
        query = {"centro": self.centro.pk, "ano_fiscal": 2026}
        response = self.api.get(pending_url, query)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["ok"])
        self.assertEqual(response.data["status"], "aberto")

        closed = self.api.post(
            reverse("despesas:exercicios-fechar"),
            {
                "centro": self.centro.pk,
                "ano_fiscal": 2026,
                "destinos": [
                    {
                        "acao": "devolver",
                        "montante": "100.00",
                        "natureza": self.custeio.pk,
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(closed.status_code, 201, closed.data)
        self.assertEqual(closed.data["operacao"], Transacao.Operacao.FECHAMENTO)

        response = self.api.get(pending_url, query)
        self.assertEqual(response.data["status"], "fechado")
        self.assertTrue(response.data["ok"])

        reopened = self.api.post(
            reverse("despesas:exercicios-reabrir"),
            {
                "centro": self.centro.pk,
                "ano_fiscal": 2026,
                "justificativa": "Reabertura para corrigir o fechamento",
            },
            format="json",
        )
        self.assertEqual(reopened.status_code, 201, reopened.data)
        self.assertEqual(reopened.data["operacao"], Transacao.Operacao.REABERTURA)
        response = self.api.get(pending_url, query)
        self.assertEqual(response.data["status"], "aberto")
