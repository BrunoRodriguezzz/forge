import re

_ITEM = re.compile(r"^\s*(\d+)\s*(?:-\s*(\d+)\s*)?$")


def parse_page_ranges(spec: str, max_page: int) -> list[int]:
    pages: set[int] = set()
    for item in spec.split(","):
        match = _ITEM.match(item)
        if match is None:
            raise ValueError(f"invalid page range: {item!r}")
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) is not None else start
        if not 1 <= start <= end <= max_page:
            raise ValueError(f"page range out of bounds: {item!r}")
        pages.update(range(start, end + 1))
    return sorted(pages)
