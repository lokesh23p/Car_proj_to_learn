---
description: Generate Google-style docstrings for all public functions in a module
argument-hint: "<path/to/module.py>"
allowed-tools: Read, Edit, Grep, Glob
---

# /document — Auto-Generate Docstrings

Add Google-style docstrings to every **public** function, method, and class in
`$ARGUMENTS`. Refuse if `$ARGUMENTS` is empty or the file does not exist.

## Rules

- **Public only.** Skip names that start with `_` (private/dunder).
- **Do not modify** existing docstrings — only add missing ones. If a docstring
  exists but is empty (`""""""`), replace it.
- **Preserve signatures.** Never change parameter names, defaults, or type hints.
- **Google style** (matches CLAUDE.md §5):

```python
def read_dtcs(self, mode: int = 3) -> list[DTC]:
    """Read diagnostic trouble codes from the connected ECU.

    Args:
        mode: OBD-II service mode. 3 = stored, 7 = pending, 0A = permanent.

    Returns:
        List of DTC objects sorted by severity descending.

    Raises:
        OBDConnectionError: If the adapter is not connected.
        UDSNegativeResponse: If the ECU rejects the request.
    """
```

- Include `Args`, `Returns`, `Raises`, and `Example` sections **only when they
  apply**. Never invent exceptions a function doesn't actually raise — grep the
  body first.
- For classes: one paragraph on purpose + an `Attributes:` block listing
  public instance attributes.
- For async functions: note "Coroutine." on the first line.

## Workflow

1. `Read` the target file.
2. Identify every public symbol that lacks a docstring.
3. For each, derive intent from: function name, type hints, body, and any
   call sites (`Grep` the codebase if needed).
4. Apply changes via `Edit` — one symbol per edit so diffs stay reviewable.
5. Print a summary: `<file> — added N docstrings, skipped M (already documented)`.

Do **not** rewrite logic, rename anything, or add new imports.
