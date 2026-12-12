def select_pages(document: list[str], pages: list[int]) -> list[str]:
    """Return the content of the given 1-based pages, in the order given."""
    return [document[page - 1] for page in pages]
