class RepositoryError(Exception):
    """Base class for repository-layer errors."""


class ItemAlreadyExistsError(RepositoryError):
    """Raised when attempting to create an item that already exists."""


class ItemNotFoundError(RepositoryError):
    """Raised when an update/read targets an item that does not exist."""
