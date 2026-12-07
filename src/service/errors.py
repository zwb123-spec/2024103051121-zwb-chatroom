"""业务异常：服务层统一抛出，由视图层翻译为 HTTP 响应。"""


class ServiceError(Exception):
    http_status = 400
    code = "bad_request"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ValidationError(ServiceError):
    http_status = 400
    code = "validation_error"


class NotAuthenticated(ServiceError):
    http_status = 401
    code = "unauthorized"


class NicknameInUse(ServiceError):
    http_status = 409
    code = "nickname_in_use"


class FloodLimited(ServiceError):
    http_status = 429
    code = "flood_limited"

    def __init__(self, retry_after: int) -> None:
        self.retry_after = max(int(retry_after), 1)
        super().__init__(f"相同内容发送过于频繁，请 {self.retry_after} 秒后再试")


class StorageUnavailable(ServiceError):
    http_status = 503
    code = "storage_unavailable"


class RedisUnavailable(ServiceError):
    http_status = 503
    code = "redis_unavailable"
