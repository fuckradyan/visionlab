import json
from itertools import islice


ERRORS = {
    400: ("invalid_request", "Проверьте параметры запроса."),
    401: ("authentication_required", "Войдите в аккаунт."),
    403: ("forbidden", "Недостаточно прав или истекла сессия."),
    404: ("not_found", "Объект не найден."),
    405: ("method_not_allowed", "Метод не поддерживается."),
    409: ("conflict", "Состояние изменилось. Обновите страницу."),
    413: ("payload_too_large", "Превышен размер запроса."),
    503: ("unavailable", "Сервис временно недоступен."),
}


def normalize_error(response):
    """Keep the original response's status, headers and legacy error field."""
    status = response.status_code
    if status < 400 or response.streaming:
        return
    code, message = ERRORS.get(status, ("internal_error", "Ошибка сервера."))
    data = {}
    if response.get("Content-Type", "").startswith("application/json"):
        data = json.loads(response.content)
        message = data.get("error") or message
    data.update(code=code, message=message, error=message)
    response.content = json.dumps(data, ensure_ascii=False).encode("utf-8")
    response["Content-Type"] = "application/json"
    response["Content-Length"] = str(len(response.content))


def collection_response(data, query, default, allowed=()):
    """Opt in to paging after access checks. Older clients receive the full document."""
    from django.http import JsonResponse

    if query is None or not any(k in query for k in ("page", "pageSize", "collection")):
        return JsonResponse(data)
    name = query.get("collection", default)
    page, size = query.get("page", "1"), query.get("pageSize", "20")
    if (name not in (default, *allowed) or name not in data
            or not all(v.isascii() and v.isdecimal() and len(v) <= 9 for v in (page, size))
            or int(page) < 1 or not 1 <= int(size) <= 100):
        return JsonResponse({"error": "Проверьте коллекцию, номер страницы и размер от 1 до 100."}, status=400)
    page, size = int(page), int(size)
    start = (page - 1) * size
    values = data[name]
    if isinstance(values, dict):
        subset = dict(islice(values.items(), start, start + size))
    else:
        subset = values[start:start + size]
    return JsonResponse({**data, name: subset, "pagination": {
        "collection": name, "page": page, "pageSize": size, "total": len(values),
        "hasNext": start + size < len(values),
    }})
