"""Domain exceptions."""


class InjectedFailure(RuntimeError):
    """Raised by the chaos policy to simulate a crash at a chosen point."""

    def __init__(self, point: str):
        super().__init__(f"chaos: injected failure at {point}")
        self.point = point


class DuplicateEffect(Exception):
    """Raised by a side-effect sink when the idempotency key was already applied."""

    def __init__(self, key: str):
        super().__init__(f"already applied: {key}")
        self.key = key
