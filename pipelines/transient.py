from __future__ import annotations

TRANSIENT_PATTERNS: tuple[str, ...] = (
    "provider list was closed",
    "NoAuthWithAWSException",
    "Failed to open file",
    "SocketTimeoutException",
    "Connection reset",
    "Connection refused",
    "TTransportException",
    "SlowDown",
    "503 Service Unavailable",
    "Read timed out",
    "EndpointConnectionError",
    "psycopg2.OperationalError",
)


def is_transient(err: BaseException | str) -> bool:
    if isinstance(err, str):
        return any(p in err for p in TRANSIENT_PATTERNS)

    if not isinstance(err, BaseException):
        return False

    queue: list[BaseException] = [err]
    seen: set[int] = set()

    while queue:
        current = queue.pop(0)
        curr_id = id(current)
        if curr_id in seen:
            continue
        seen.add(curr_id)

        str_val = str(current)
        repr_val = repr(current)
        mod_name = getattr(type(current), "__module__", "") or ""
        cls_name = getattr(type(current), "__name__", "") or ""
        qual_name = f"{mod_name}.{cls_name}"
        type_str = str(type(current))

        if mod_name.startswith("psycopg2") and cls_name == "OperationalError":
            return True

        for p in TRANSIENT_PATTERNS:
            if (
                p in str_val
                or p in repr_val
                or p in qual_name
                or p in type_str
                or p == cls_name
            ):
                return True

        for arg in getattr(current, "args", ()):
            if isinstance(arg, str):
                for p in TRANSIENT_PATTERNS:
                    if p in arg:
                        return True

        if current.__cause__ is not None:
            queue.append(current.__cause__)
        if current.__context__ is not None:
            queue.append(current.__context__)

    return False
