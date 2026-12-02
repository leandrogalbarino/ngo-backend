import datetime as dt
from decimal import Decimal
from io import StringIO

from despesas import saldos
from despesas.models import (
    Empenho,
    Finalidade,
    Lancamento,
    Natureza,
    TipoMovimento,
    Transacao,
)
from django.core.management import call_command
from django.test import TestCase
from entidades.models import Centro, Unidade

from ngo_ccsh.management.commands.seed_dev_database import (
    DEMO_PREFIX,
    mapear_unidade_pai,
)


class UnitHierarchyMappingTests(TestCase):
    def test_finds_nearest_same_center_parent_preserving_segment_widths(self):
        rows = [
            {
                "ID_UNIDADE_INTERNA": "1",
                "ID_CENTRO_INTERNO": "10",
                "COD_ESTRUTURADO": "01.00.00.00.0.0",
            },
            {
                "ID_UNIDADE_INTERNA": "2",
                "ID_CENTRO_INTERNO": "10",
                "COD_ESTRUTURADO": "01.31.00.00.0.0",
            },
            {
                "ID_UNIDADE_INTERNA": "3",
                "ID_CENTRO_INTERNO": "10",
                "COD_ESTRUTURADO": "01.31.00.01.0.0",
            },
            {
                "ID_UNIDADE_INTERNA": "4",
                "ID_CENTRO_INTERNO": "20",
                "COD_ESTRUTURADO": "02.31.00.00.0.0",
            },
            {
                "ID_UNIDADE_INTERNA": "5",
                "ID_CENTRO_INTERNO": "21",
                "COD_ESTRUTURADO": "02.31.00.01.0.0",
            },
        ]

        self.assertEqual(
            mapear_unidade_pai(rows),
            {1: None, 2: 1, 3: 2, 4: None, 5: None},
        )

    def test_rejects_duplicate_or_malformed_structured_codes(self):
        row = {
            "ID_UNIDADE_INTERNA": "1",
            "ID_CENTRO_INTERNO": "10",
            "COD_ESTRUTURADO": "1.31.00.00.0.0",
        }
        with self.assertRaises(ValueError):
            mapear_unidade_pai([row])
        with self.assertRaises(ValueError):
            mapear_unidade_pai([row, {**row, "ID_UNIDADE_INTERNA": "2"}])


class LegacyDatabaseSeedTests(TestCase):
    def test_converts_catalogs_and_loads_unit_hierarchy(self):
        call_command("seed_dev_database", stdout=StringIO())

        self.assertEqual(Unidade.objects.count(), 2544)
        self.assertEqual(
            Unidade.objects.filter(unidade_pai__isnull=False).count(), 2519
        )
        self.assertTrue(Natureza.objects.exists())
        self.assertTrue(Finalidade.objects.exists())
        self.assertEqual(TipoMovimento.objects.count(), 12)
        self.assertFalse(
            Finalidade.objects.filter(pk__in=[36, 37, 39, 40, 41, 42, 43, 44]).exists()
        )

    def test_creates_valid_financial_demo_for_center_91_and_is_idempotent(self):
        output = StringIO()
        call_command("seed_dev_database", stdout=output)

        ano = dt.date.today().year
        prefixo = f"{DEMO_PREFIX} {ano}]"
        centro = Centro.objects.get(pk=91)
        unidade = Unidade.objects.get(pk=91)
        self.assertEqual(unidade.centro_id, centro.pk)

        transacoes = Transacao.objects.filter(justificativa__startswith=prefixo)
        self.assertEqual(transacoes.count(), 8)
        self.assertEqual(
            transacoes.filter(operacao=Transacao.Operacao.CREDITO).count(), 2
        )
        self.assertEqual(
            transacoes.filter(operacao=Transacao.Operacao.REFORCO).count(), 2
        )
        self.assertEqual(
            transacoes.filter(operacao=Transacao.Operacao.DISTRIBUICAO).count(), 3
        )
        self.assertEqual(
            transacoes.filter(operacao=Transacao.Operacao.DESPESA).count(), 1
        )

        empenhos = Empenho.objects.filter(
            centro=centro,
            ano_fiscal=ano,
            numero_empenho__in=[f"SEED-CUS-{ano}", f"SEED-CAP-{ano}"],
        )
        self.assertEqual(empenhos.count(), 2)
        empenho_custeio = empenhos.get(numero_empenho=f"SEED-CUS-{ano}")
        self.assertEqual(saldos.saldo_empenho(empenho_custeio), Decimal("17500.00"))

        linhas_unidade = Lancamento.objects.filter(
            transacao__justificativa__startswith=prefixo,
            unidade=unidade,
        )
        self.assertEqual(linhas_unidade.count(), 3)
        self.assertEqual(
            saldos.saldo_unidade(unidade, ano, Natureza.objects.get(nome="Custeio")),
            Decimal("9500.00"),
        )

        call_command("seed_dev_database", stdout=StringIO())
        self.assertEqual(
            Transacao.objects.filter(justificativa__startswith=prefixo).count(), 8
        )
