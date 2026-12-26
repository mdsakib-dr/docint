"""Typed ingestion errors. `code` is stored in documents.error_code and shown in the UI."""

# Codes that mean "the file itself is the problem": reprocessing will not help.
PERMANENT_CODES = {
    "EMPTY_FILE", "FILE_TOO_LARGE", "UNSUPPORTED_TYPE", "CORRUPT_FILE",
    "ENCRYPTED_FILE", "TOO_MANY_PAGES", "IMAGE_TOO_LARGE", "NO_CONTENT",
}
# Codes that may succeed on retry (environment / transient / engine issues).
RETRYABLE_CODES = {"OCR_UNAVAILABLE", "OCR_FAILED", "PARSE_FAILED", "FILE_NOT_FOUND"}


class IngestionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE_CODES
