class AdapterError(RuntimeError):
    def __init__(self, source: str, code: str, message: str):
        super().__init__(message)
        self.source = source
        self.code = code
        self.message = message
