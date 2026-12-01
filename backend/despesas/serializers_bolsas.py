from django.core.exceptions import ValidationError as DjangoValidationError
from entidades.models import Centro, Pessoa, Unidade
from rest_framework import serializers

from despesas import services
from despesas.api_errors import api_validation_detail
from despesas.models import (
    Empenho,
    Finalidade,
    ListaSIAFI,
    Natureza,
    ParcelaBolsa,
    VinculoBolsa,
)


class VinculoBolsaSerializer(serializers.ModelSerializer):
    id_bolsista = serializers.PrimaryKeyRelatedField(
        queryset=Pessoa.objects.all(), source="bolsista"
    )
    id_unidade = serializers.PrimaryKeyRelatedField(
        queryset=Unidade.objects.all(), source="unidade"
    )
    id_finalidade = serializers.PrimaryKeyRelatedField(
        queryset=Finalidade.objects.all(), source="finalidade"
    )

    bolsista = serializers.StringRelatedField(read_only=True)
    unidade = serializers.StringRelatedField(read_only=True)
    finalidade = serializers.StringRelatedField(read_only=True)

    class Meta:
        model = VinculoBolsa
        fields = [
            "id_vinculo_bolsa",
            "id_bolsista",
            "bolsista",
            "id_unidade",
            "unidade",
            "id_finalidade",
            "finalidade",
            "valor_mensal",
            "inicio",
            "fim",
        ]
        read_only_fields = ["id_vinculo_bolsa"]

    def validate(self, attrs):
        valor = attrs.get("valor_mensal")
        inicio = attrs.get("inicio")
        fim = attrs.get("fim")
        if valor is not None and valor <= 0:
            raise serializers.ValidationError(
                {"valor_mensal": "O valor mensal precisa ser maior que zero."}
            )
        if inicio is not None and fim is not None and fim < inicio:
            raise serializers.ValidationError(
                {"fim": "A data final precisa ser igual ou posterior à inicial."}
            )
        return attrs

    def create(self, validated_data):
        try:
            return super().create(validated_data)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(api_validation_detail(exc)) from exc


class ParcelaBolsaSerializer(serializers.ModelSerializer):
    id_vinculo_bolsa = serializers.IntegerField(source="vinculo_id", read_only=True)
    id_lista_siafi = serializers.IntegerField(source="lista_id", read_only=True)
    empenho_previsto = serializers.IntegerField(
        source="empenho_previsto_id", read_only=True
    )

    class Meta:
        model = ParcelaBolsa
        fields = [
            "id_parcela_bolsa",
            "id_vinculo_bolsa",
            "id_lista_siafi",
            "competencia",
            "ano_fiscal",
            "valor",
            "status",
            "empenho_previsto",
        ]
        read_only_fields = fields


class ParcelaAlocacaoSerializer(serializers.Serializer):
    empenho_previsto = serializers.PrimaryKeyRelatedField(
        queryset=Empenho.objects.all(),
        required=False,
        allow_null=True,
        help_text="ID do empenho que pagará esta parcela.",
    )

    def save(self, *, parcela):
        try:
            return services.alocar_parcela(
                parcela, self.validated_data.get("empenho_previsto")
            )
        except (DjangoValidationError, services.RegraDeNegocio) as exc:
            raise serializers.ValidationError(
                api_validation_detail(exc, field="empenho_previsto")
            ) from exc


class ParcelaListaSIAFISerializer(serializers.ModelSerializer):
    bolsista = serializers.CharField(
        source="vinculo.bolsista.nome_pessoa", read_only=True
    )

    class Meta:
        model = ParcelaBolsa
        fields = ["id_parcela_bolsa", "bolsista", "competencia", "valor"]
        read_only_fields = fields


class ListaSIAFIReadSerializer(serializers.ModelSerializer):
    id_centro = serializers.IntegerField(source="centro_id", read_only=True)
    centro = serializers.StringRelatedField(read_only=True)
    id_transacao = serializers.IntegerField(source="transacao_id", read_only=True)
    total = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)
    parcelas = ParcelaListaSIAFISerializer(many=True, read_only=True)

    class Meta:
        model = ListaSIAFI
        fields = [
            "id_lista_siafi",
            "id_centro",
            "centro",
            "competencia",
            "ano_fiscal",
            "numero_siafi",
            "status",
            "id_transacao",
            "criada_em",
            "total",
            "parcelas",
        ]
        read_only_fields = fields


class ListaSIAFICreateSerializer(serializers.Serializer):
    id_centro = serializers.PrimaryKeyRelatedField(queryset=Centro.objects.all(), source="centro")
    competencia = serializers.DateField()

    def create(self, validated_data):
        return services.criar_lista(**validated_data)


class ListaSIAFIIncluirParcelasSerializer(serializers.Serializer):
    parcelas = serializers.PrimaryKeyRelatedField(
        queryset=ParcelaBolsa.objects.all(),
        many=True,
        allow_empty=False,
        help_text="IDs das parcelas já alocadas; aloque cada parcela antes de incluí-la.",
    )

    def save(self, *, lista):
        try:
            return services.incluir_parcelas(lista, self.validated_data["parcelas"])
        except (DjangoValidationError, services.RegraDeNegocio) as exc:
            if isinstance(exc, services.ParcelaNaoIncluivel):
                detail = {"parcelas": [str(exc)]}
            else:
                field = (
                    "parcelas"
                    if isinstance(exc, DjangoValidationError)
                    else None
                )
                detail = api_validation_detail(exc, field=field)
            raise serializers.ValidationError(detail) from exc


class DivisaoEmpenhoSerializer(serializers.Serializer):
    empenho = serializers.PrimaryKeyRelatedField(queryset=Empenho.objects.all())
    valor = serializers.DecimalField(max_digits=15, decimal_places=2)


class DivisaoParcelaSerializer(serializers.Serializer):
    parcela = serializers.PrimaryKeyRelatedField(queryset=ParcelaBolsa.objects.all())
    partes = DivisaoEmpenhoSerializer(many=True, allow_empty=False)


class ListaSIAFIPagamentoSerializer(serializers.Serializer):
    numero_siafi = serializers.CharField(max_length=64, trim_whitespace=True)
    divisoes = DivisaoParcelaSerializer(
        many=True,
        required=False,
        help_text=(
            'Para informar o empenho de uma parcela, envie, por exemplo, [{"parcela": '
            '1, "partes": [{"empenho": 2, "valor": "100.00"}]}].'
        ),
    )

    def save(self, *, lista, usuario):
        divisoes = {}
        for entry in self.validated_data.get("divisoes", []):
            parcela = entry["parcela"]
            if parcela.lista_id != lista.pk:
                raise serializers.ValidationError(
                    {"divisoes": f"A parcela {parcela.pk} não pertence a esta lista."}
                )
            if parcela.pk in divisoes:
                raise serializers.ValidationError(
                    {
                        "divisoes": f"A parcela {parcela.pk} foi informada mais de uma vez."
                    }
                )
            divisoes[parcela.pk] = [
                (parte["empenho"], parte["valor"]) for parte in entry["partes"]
            ]
        try:
            return services.pagar_lista(
                lista,
                usuario,
                self.validated_data["numero_siafi"],
                divisoes=divisoes,
            )
        except (DjangoValidationError, services.RegraDeNegocio) as exc:
            field = (
                "divisoes"
                if isinstance(
                    exc,
                    (DjangoValidationError, services.EmpenhoPrevistoObrigatorio),
                )
                else None
            )
            raise serializers.ValidationError(
                api_validation_detail(exc, field=field)
            ) from exc


class DestinoSaldoSerializer(serializers.Serializer):
    acao = serializers.ChoiceField(choices=[services.TRANSPORTAR, services.DEVOLVER])
    montante = serializers.DecimalField(max_digits=15, decimal_places=2)
    empenho = serializers.PrimaryKeyRelatedField(
        queryset=Empenho.objects.all(), required=False, allow_null=True
    )
    unidade = serializers.PrimaryKeyRelatedField(
        queryset=Unidade.objects.all(), required=False, allow_null=True
    )
    novo_empenho = serializers.PrimaryKeyRelatedField(
        queryset=Empenho.objects.all(), required=False, allow_null=True
    )
    natureza = serializers.PrimaryKeyRelatedField(
        queryset=Natureza.objects.all(), required=False, allow_null=True
    )


class FecharExercicioSerializer(serializers.Serializer):
    centro = serializers.PrimaryKeyRelatedField(queryset=Centro.objects.all())
    ano_fiscal = serializers.IntegerField(min_value=1, max_value=32767)
    destinos = DestinoSaldoSerializer(many=True, allow_empty=True)


class ReabrirExercicioSerializer(serializers.Serializer):
    centro = serializers.PrimaryKeyRelatedField(queryset=Centro.objects.all())
    ano_fiscal = serializers.IntegerField(min_value=1, max_value=32767)
    justificativa = serializers.CharField(allow_blank=False, trim_whitespace=True)
