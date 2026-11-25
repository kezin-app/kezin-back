"""Cross-module ports (AD-3): Protocols and frozen value types from the port registry `_ports.md`.

Each file names its owner module. The owner implements the port and `app/core/dependencies.py`
binds it; consumers import only from this package, never from the owner's module.
"""
