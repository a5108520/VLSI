class FrontendError(Exception):
    """Base class for frontend failures that are not HDL diagnostics."""


class FrontendUnavailableError(FrontendError):
    """The frontend's compiler is not installed / cannot run."""


class FrontendNotImplementedError(FrontendError):
    """Functionality is planned but NOT IMPLEMENTED in this milestone."""
