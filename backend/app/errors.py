class DomainError(Exception):
    def __init__(self, status: int, key: str, message: str):
        self.status, self.key, self.message = status, key, message
        super().__init__(message)


def not_found():
    raise DomainError(404, "not_found", "内容不存在或无权访问")


def conflict():
    raise DomainError(409, "revision_conflict", "版本或状态已变更，请刷新后重试")
