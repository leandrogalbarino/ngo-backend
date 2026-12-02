from despesas.filters import AlmoxarifadoFilterSet
from despesas.models import Almoxarifado
from despesas.serializers import AlmoxarifadoSerializer
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.filters import OrderingFilter


class AlmoxarifadoViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AlmoxarifadoSerializer
    queryset = (
        Almoxarifado.objects.all()
        .select_related("unidade_sie")
        .order_by("unidade_sie_id")
    )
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
