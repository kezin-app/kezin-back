# Python Style

- Write simple, typed Python with explicit function signatures and clear return types.
- Prefer descriptive snake_case names that expose intent, especially boolean names such as `is_active`, `has_permission`, and `should_refresh`.
- Use clear import and function names. Do not use symbolic or unclear aliases such as `_` for localization or other application behavior.
- Keep functions focused. Extract smaller functions when a function mixes validation, persistence, formatting, and orchestration.
- Prefer early guard clauses for invalid inputs and exceptional states. Keep the successful path easy to scan.
- Avoid unnecessary `else` blocks after `return`, `raise`, `continue`, or `break`.
- Do not add explanatory code comments. Make the code readable through names, types, structure, and small functions.
- Use classes where they model durable behavior or state, such as use cases, repositories, integrations, models, and schemas. Do not create classes just to group stateless functions.
- Prefer structured objects over loose dictionaries for data crossing module boundaries.
