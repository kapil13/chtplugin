"""Which language a question is in, so the model can be told instead of left to guess."""
import re

# Common Hindi words typed in English letters. None of them is also a common English word.
HINGLISH = frozenset(
    "hai hain kya kab kaun kahan kyun kaise kitna kitni kitne ka ki ke ko liye aur nahi nahin mein "
    "se tak wala wali milta milti milega hota hoti chahiye karna karni jaye jaaye lagta lagti "
    "batao bataye bataiye".split()
)


def detect(question: str) -> str:
    """'Hindi' (Devanagari), 'Hinglish' or 'English'."""
    letters = [c for c in question if c.isalpha() or "\u0900" <= c <= "\u097f"]
    if sum("\u0900" <= c <= "\u097f" for c in letters) > 0.3 * len(letters):
        return "Hindi"
    words = set(re.findall(r"[a-z]+", question.lower()))
    return "Hinglish" if words & HINGLISH else "English"
