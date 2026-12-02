from despesas.filters import AlmoxarifadoFilterSet
from despesas.models import Almoxarifado
from despesas.reports import almoxarifado_report_sheet, export_report
from despesas.serializers import AlmoxarifadoSerializer
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter


class AlmoxarifadoViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = (
        Almoxarifado.objects.all()
        .select_related("unidade_sie")
        .order_by("unidade_sie_id")
    )
    serializer_class = AlmoxarifadoSerializer
    filter_backends = (DjangoFilterBackend, OrderingFilter)
    filterset_class = AlmoxarifadoFilterSet
    ordering_fields = [
        "id_almox",
        "nome_almox",
        "cod_estruturado",
        "nome_unidade",
        "saldo",
    ]
    ordering = ["unidade_sie_id"]

    @action(detail=False, methods=["get"], url_path="exportar")
    def exportar(self, request):
        almoxarifados = list(self.filter_queryset(self.get_queryset()))
        return export_report(
            request,
            "almoxarifados",
            "Relatório de almoxarifados",
            almoxarifado_report_sheet(almoxarifados),
        )
