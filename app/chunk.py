"""Cut blocks into search-sized chunks. A chunk never mixes headings or text with a table."""
import re

# shortcut: counted in characters, not model tokens; tune once retrieval can be measured.
MAX_CHARS = 1600
SENTENCE_END = re.compile(r"(?<=[.!?।॥])\s+")


def pieces(text: str, size: int) -> list[str]:
    """Sentences, cutting one at spaces (or anywhere) only if it is longer than a chunk."""
    result = []
    for sentence in SENTENCE_END.split(text):
        while len(sentence) > size:
            cut = sentence.rfind(" ", 0, size + 1)
            cut = cut if cut > 0 else size
            result.append(sentence[:cut])
            sentence = sentence[cut:].lstrip()
        if sentence:
            result.append(sentence)
    return result


PASSAGE_CHARS = 400


def passages(content: str) -> list[str]:
    """The sentences and table rows of a chunk."""
    return [piece for line in content.split("\n") for piece in pieces(line, PASSAGE_CHARS) if piece.strip()]


def pack(parts, size, separator, overlap):
    """Join (page, text) parts into (first page, last page, content) of at most `size` characters."""
    group, length, fresh = [], 0, False
    for page, text in parts:
        if group and length + len(separator) + len(text) > size:
            yield group[0][0], group[-1][0], separator.join(t for _, t in group)
            # Repeat the last sentence, so an answer cut in two is whole in one chunk.
            last = group[-1]
            group = [last] if overlap and len(last[1]) + len(separator) + len(text) <= size else []
            length = len(last[1]) if group else 0
        length += len(text) + (len(separator) if group else 0)
        group.append((page, text))
        fresh = True
    if fresh:
        yield group[0][0], group[-1][0], separator.join(t for _, t in group)


def chunks(blocks: list[dict], size: int = MAX_CHARS) -> list[dict]:
    result, run = [], []

    def flush():
        if not run:
            return
        kind, heading = run[0]["kind"], run[0]["heading"]
        table = kind == "table"
        separator = "\n" if table else " "
        parts = []
        for block in run:
            # Table rows stay whole where they fit; text is cut between sentences.
            units = block["content"].split("\n") if table else [block["content"]]
            parts += [(block["page"], p) for unit in units for p in pieces(unit, size)]
        for first, last, content in pack(parts, size, separator, overlap=not table):
            result.append({"page": first, "page_end": last, "kind": kind,
                           "heading": heading, "content": content})
        run.clear()

    for block in blocks:
        # Text runs on across pages. Each table block has its own columns, so it stands alone.
        if run and (block["kind"] == "table" or run[0]["kind"] == "table"
                    or block["heading"] != run[0]["heading"]):
            flush()
        run.append(block)
    flush()
    return result
