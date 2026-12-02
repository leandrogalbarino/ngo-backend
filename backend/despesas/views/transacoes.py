from decimal import Decimal

from despesas.filters import TransacaoFilterSet
from despesas.models import Lancamento, TipoMovimento, Transacao
from despesas.reports import export_report, transaction_report_sheets
from despesas.serializers import (
    OperationTransacaoDataSerializer,
    TipoMovimentoSerializer,
    TransacaoCorrecaoSerializer,
    TransacaoOperationSerializer,
    TransacaoReadSerializer,
)
from django.db.models import DecimalField, Sum, Value
from django.db.models.functions import Coalesce
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter
from rest_framework.response import Response
from rest_framework.views import APIView


class TransacoesViewSet(viewsets.ModelViewSet):
    queryset = (
        Transacao.objects.select_related("usuario", "beneficiario", "corrige")
        .prefetch_related("lancamentos", "documentos")
        .annotate(
            montante=Coalesce(
                Sum("lancamentos__montante"),
                Value(Decimal("0.00")),
                output_field=DecimalField(max_digits=15, decimal_places=2),
            )
        )
    )
    serializer_class = TransacaoReadSerializer
    http_method_names = ["get", "post"]
    filter_backends = (DjangoFilterBackend, OrderingFilter)
    filterset_class = TransacaoFilterSet
    ordering_fields = ["id_transacao", "data", "criada_em"]
    ordering = ["-data", "-id_transacao"]

    def create(self, request, *args, **kwargs):
        operation = TransacaoOperationSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        operation.is_valid(raise_exception=True)
        transacao = operation.save()
        result = self.get_serializer(transacao)
        return Response(
            result.data,
            status=status.HTTP_201_CREATED,
            headers=self.get_success_headers(result.data),
        )

    @action(detail=False, methods=["get"], url_path="exportar")
    def exportar(self, request):
        transacoes = list(
            self.filter_queryset(self.get_queryset())
            .select_related("lista_siafi")
            .prefetch_related("documentos__tipo_documento")
        )
        transacao_ids = [transacao.pk for transacao in transacoes]
        lancamentos = (
            Lancamento.objects.filter(transacao_id__in=transacao_ids)
            .select_related(
                "transacao",
                "tipo_movimento",
                "natureza",
                "unidade",
                "finalidade",
                "empenho__finalidade",
            )
            .order_by("transacao__data", "transacao_id", "id_lancamento")
        )
        sheets = transaction_report_sheets(transacoes, lancamentos)
        return export_report(request, "transacoes", "Extrato de transações", sheets)

    @action(detail=True, methods=["post"], url_path="corrigir")
    def corrigir(self, request, pk=None):
        transacao = self.get_object()
        correction = TransacaoCorrecaoSerializer(data=request.data)
        correction.is_valid(raise_exception=True)
        nova_transacao = correction.save(transacao=transacao, usuario=request.user)
        return Response(
            self.get_serializer(nova_transacao).data,
            status=status.HTTP_201_CREATED,
        )


class TipoMovimentoViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = TipoMovimento.objects.all().order_by("id_tipo_movimento")
    serializer_class = TipoMovimentoSerializer


class TransacaoOperationViewSet(APIView):
    serializer_class = OperationTransacaoDataSerializer

    def get(self, request):
        serializer = OperationTransacaoDataSerializer(data={})
        serializer.is_valid(raise_exception=True)
        return Response(serializer.data)
