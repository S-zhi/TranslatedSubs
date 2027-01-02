class MediaError(Exception):
    def __init__(self, exit_code, code, message=None):
        self.exit_code = exit_code
        self.code = code
        self.message = message or code.replace("_", " ")
        super().__init__(self.message)

    def payload(self):
        return dict(
            code=self.code,
            message=self.message,
            retryable=self.exit_code in (5, 11, 130),
        )


def require(condition, number=8, code="schema_invalid", message=None):
    if not condition:
        raise MediaError(number, code, message)


def sanitize(exc):
    if isinstance(exc, MediaError):
        return exc
    if isinstance(exc, KeyboardInterrupt):
        return MediaError(130, "interrupted")
    if isinstance(exc, OSError):
        return MediaError(11, "disk_full" if exc.errno == 28 else "write_failed")
    return MediaError(1, "internal_error")
