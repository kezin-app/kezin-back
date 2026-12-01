class ModerationTargetReaderRegistryError(RuntimeError):
    """The `ModerationTargetReader` bindings do not cover the target types exactly once.

    A wiring error found at startup, never an API error.
    """
