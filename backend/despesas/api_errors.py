from django.core.exceptions import ValidationError as DjangoValidationError

from despesas import services


def api_validation_detail(exc, *, field=None):
    detail = (
        services.detalhe_validacao(exc)
        if isinstance(exc, DjangoValidationError)
        else str(exc)
    )
    if isinstance(detail, dict):
        return detail

    messages = detail if isinstance(detail, (list, tuple)) else [detail]
    return {field or "non_field_errors": messages}
