"""Shared plumbing of every `/v1/admin` operation (BRQ-13 R6, R7, R11; admin foundation story 13-5).

The package `__init__` re-exports nothing, because `roles` and `idempotency` import the staff
token validation from `app/core`, which imports the composition root that imports `audit`; admin
stories import from the submodules.
"""
