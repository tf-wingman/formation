"""Domain errors mapped by HTTP and CLI adapters."""
class Conflict(ValueError):
    pass


class Missing(KeyError):
    pass
