from rest_framework.views import exception_handler
from .correlation import get_correlation_id


def unified_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None

    detail = response.data
    if isinstance(detail, dict) and "detail" in detail:
        message = str(detail["detail"])
        errors = None
    elif isinstance(detail, list):
        message = str(detail[0]) if detail else "İstek işlenemedi."
        errors = detail
    else:
        message = "Doğrulama veya istek hatası."
        errors = detail

    response.data = {
        "error": {
            "status": response.status_code,
            "code": getattr(exc, "default_code", "error"),
            "message": message,
            "details": errors,
            "correlation_id": get_correlation_id(),
        }
    }
    return response