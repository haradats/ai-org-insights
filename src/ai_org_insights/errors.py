"""Errors raised by providers, storage, and the CLI."""


class AoiError(Exception):
    """Base error. The CLI prints these and exits 2."""


class ProviderHttpError(AoiError):
    """The remote API returned an error or an empty/invalid body."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class UnsupportedCapability(AoiError):
    """The provider does not expose this kind of data."""

    def __init__(self, provider: str, capability: str, detail: str = "") -> None:
        message = f"{provider} does not support {capability}"
        if detail:
            message = f"{message}: {detail}"
        super().__init__(message)
        self.provider = provider
        self.capability = capability


class ConfigError(AoiError):
    """Settings or metadata could not be loaded."""


class ExportError(AoiError):
    """A CSV or Parquet export failed."""
