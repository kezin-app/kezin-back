def unstorable_text_reason(text: str) -> str | None:
    """Return why PostgreSQL jsonb cannot store `text`, or `None` when it can.

    jsonb refuses the NUL character and text that is not valid Unicode, such as a lone surrogate.
    """
    if "\x00" in text:
        return "a NUL character, which jsonb cannot store"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return "text that is not valid Unicode"
    return None
