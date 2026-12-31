"""Amounts and dates: check their values are the source's, then show them in digits.

The model is asked to copy. Turning number words into digits is done here, and only when it is certain;
otherwise the document's words stay.
"""
import re
import unicodedata

# 0 to 99 in order.
_HINDI = """
शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस
बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस
तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस
चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास
पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ
साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर
सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी
अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी
नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे
"""
_HINDI_OTHER = {"पन्द्रह": 15, "छः": 6, "छे": 6, "इकत्तीस": 31, "उनचालीस": 39, "चौआलीस": 44, "छयालीस": 46,
                "तिरेपन": 53, "चौबन": 54, "तिरेसठ": 63, "सरसठ": 67, "उनासी": 79, "सतासी": 87}
_ENGLISH = """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen
sixteen seventeen eighteen nineteen"""
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety"
# Hindi typed in English letters is spelt many ways. A spelling not listed here is left alone.
_HINGLISH = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhah": 6, "chhe": 6,
    "saat": 7, "sat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12, "baarah": 12,
    "terah": 13, "chaudah": 14, "pandrah": 15, "solah": 16, "satrah": 17, "atharah": 18, "unnis": 19,
    "bees": 20, "ikkis": 21, "bais": 22, "teis": 23, "chaubis": 24, "pachis": 25, "pachees": 25,
    "pacchis": 25, "tees": 30, "battis": 32, "battees": 32, "paintis": 35, "chalis": 40, "chalees": 40,
    "paintalis": 45, "pachas": 50, "pachaas": 50, "pachpan": 55, "saath": 60, "painsath": 65,
    "sattar": 70, "pachattar": 75, "pachhattar": 75, "assi": 80, "pachasi": 85, "nabbe": 90,
    "pachanve": 95,
}
_MULTIPLIER_WORDS = {
    100: "सौ hundred sau", 1000: "हजार thousand hazaar hazar hajar", 100_000: "लाख lakh lac lakhs",
    10_000_000: "करोड़ crore crores karod",
}
_FRACTION_WORDS = {"साढ़े": "half", "sadhe": "half", "saadhe": "half", "saade": "half",
                   "सवा": "quarter", "sawa": "quarter", "sava": "quarter",
                   "पौने": "less", "paune": "less", "pone": "less"}
_WHOLE_WORDS = {"डेढ़": 1.5, "dedh": 1.5, "ढाई": 2.5, "dhai": 2.5, "dhaai": 2.5}
_MONTHS = """january february march april may june july august september october november december
जनवरी फरवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर"""
# Also ordinary words ("do", "one", "एक"): alone they are neither checked nor converted.
_AMBIGUOUS = {"एक", "दो", "one", "ek", "do", "char", "sat", "teen", "das", "bees", "tees", "saath"}
# A romanised amount is converted only when one of these follows, so an unlisted spelling
# after it ("ek sau pachchis") cannot cut the number in two.
_AFTER_ROMANISED = {"", "rupaye", "rupaya", "rupay", "rupees", "rupee", "rs", "hai", "hain", "baje",
                    "ka", "ki", "ke", "per", "tak", "se"}

TOKEN = re.compile(r"\d+(?:[.,:]\d+)*|[A-Za-z]+|[\u0900-\u0963\u0971-\u097f]+")
CITATION = re.compile(r"\[\s*(\d+(?:\s*,\s*\d+)*)\s*\]")


def key(word: str) -> str:
    """One spelling for matching: lower case, no nukta (हज़ार = हजार), ँ = ं, plain digits."""
    word = unicodedata.normalize("NFD", word).replace("\u093c", "").replace("\u0901", "\u0902").casefold()
    if word[0].isdigit():
        return "".join(str(int(c)) if c.isdigit() else c for c in word).replace(",", "")
    return word


VALUES = {key(w): n for n, w in enumerate(_HINDI.split())}
VALUES.update({key(w): n for w, n in _HINDI_OTHER.items()})
VALUES[key("पांच")] = 5
VALUES.update({w: n for n, w in enumerate(_ENGLISH.split())})
VALUES.update({w: 20 + 10 * n for n, w in enumerate(_TENS.split())})
ROMANISED = {**_HINGLISH}
VALUES.update(ROMANISED)
MULTIPLIERS = {key(w): n for n, words in _MULTIPLIER_WORDS.items() for w in words.split()}
FRACTIONS = {key(w): kind for w, kind in _FRACTION_WORDS.items()}
WHOLES = {key(w): n for w, n in _WHOLE_WORDS.items()}
MONTHS = {key(w): n % 12 + 1 for n, w in enumerate(_MONTHS.split())}
NUMBER_KEYS = {*VALUES, *MULTIPLIERS, *FRACTIONS, *WHOLES, "million", "billion"}
TIME_WORDS = {key("बजे"), "baje"}
# A lone "दो" or "one" is a number when one of these follows ("kar do" and "which one" are not).
_UNITS = {key(w) for w in """बजे दिन महीने महीना साल वर्ष घंटे घंटा हफ्ते सप्ताह रुपये रुपए baje din mahine mahina
saal ghante ghanta hafte rupaye rupay rupees rupee day days week weeks month months year years hour hours
minute minutes""".split()}
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_HOUR = r"(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_CLOCK = re.compile(rf"\b(?:(half past|quarter past|quarter to)\s+{_HOUR}|{_HOUR}[ -](fifteen|thirty|forty[ -]five))\b",
                    re.IGNORECASE)


def spoken_clock(text: str) -> str:
    """English times said in words ("half past one", "eight thirty") as 1:30 and 8:30."""
    def clock(match):
        phrase, after, before, minute = match.groups()
        hour = VALUES[(after or before).lower()]
        if minute:
            return f"{hour}:{ {'fifteen': 15, 'thirty': 30}.get(minute.lower(), 45)}"
        phrase = phrase.lower()
        if phrase == "quarter to":
            return f"{(hour - 2) % 12 + 1}:45"
        return f"{hour}:{30 if phrase == 'half past' else 15}"

    return _CLOCK.sub(clock, text)


def _is_number(word: str) -> bool:
    return word[0].isdigit() or word in NUMBER_KEYS


def runs(text: str) -> list[dict]:
    """Every stretch of number words, digits and month names that stand next to each other."""
    masked = CITATION.sub(lambda m: "|" * len(m[0]), text)
    tokens = [(m.start(), m.end(), key(m[0])) for m in TOKEN.finditer(masked)]
    found, i = [], 0

    def joined(a, b):
        return re.fullmatch(r"[ \t\-]*", masked[tokens[a][1]:tokens[b][0]]) is not None

    def wanted(n):
        return _is_number(tokens[n][2]) or tokens[n][2] in MONTHS

    while i < len(tokens):
        if not wanted(i):
            i += 1
            continue
        j = i
        while j + 1 < len(tokens) and joined(j, j + 1):
            word = tokens[j + 1][2]
            if wanted(j + 1):
                j += 1
            elif (word == "and" and MULTIPLIERS.get(tokens[j][2]) and j + 2 < len(tokens)
                  and joined(j + 1, j + 2) and wanted(j + 2)):
                j += 2  # "five hundred and fifty"
            else:
                break
        words = [t[2] for t in tokens[i:j + 1] if t[2] != "and"]
        following = masked[tokens[j][1]:].lstrip(" \t")
        after = tokens[j + 1][2] if j + 1 < len(tokens) and joined(j, j + 1) else ""
        before = tokens[i - 1][2] if i and joined(i - 1, i) else ""
        found.append({"start": tokens[i][0], "end": tokens[j][1], "words": words, "after": after,
                      "before": before, "ends_clause": not following or not following[0].isalnum()})
        i = j + 1
    return found


def _checkable(words: list[str]) -> bool:
    """A lone "एक" or a lone month is just a word."""
    if all(w in MONTHS for w in words):
        return False
    return not (len(words) == 1 and words[0] in _AMBIGUOUS)


def _value(words: list[str]):
    """(number, kind of fraction used on its own) or None when the words are not one clear number."""
    total, group, fraction, limit = 0.0, None, None, 10_000_000 * 10
    for word in words:
        if word in FRACTIONS:
            if group is not None or fraction:
                return None
            fraction = FRACTIONS[word]
        elif word in MULTIPLIERS:
            size = MULTIPLIERS[word]
            if size >= limit:
                return None
            if group is None:
                if fraction != "quarter":
                    return None  # a bare "हजार": how many is not said
                group, fraction = 1.25, "used"  # सवा लाख
            elif fraction and fraction != "used":
                group += {"half": 0.5, "quarter": 0.25, "less": -0.25}[fraction]
                fraction = "used"
            if size > 100 and group >= 100 and not total:
                return None  # "five hundred thousand": not how these documents count
            total += group * size
            group, limit = None, size
        else:
            if word[0].isdigit():
                if not re.fullmatch(r"\d+(\.\d+)?", word):
                    return None
                number = float(word)
            elif word in WHOLES:
                number = WHOLES[word]
            elif word in VALUES:
                number = VALUES[word]
            else:
                return None
            if fraction == "used":
                return None  # nothing may follow a साढ़े group
            if group is None:
                group = number
            elif group in range(20, 100, 10) and 0 < number < 10 and word.isascii():
                group += number  # "twenty five"
            else:
                return None  # "दो तीन" means two or three
    if fraction and fraction != "used":
        if group is None or total:
            return None
        return group, fraction  # a time, if anything
    if group is not None:
        if total and (group >= limit or group >= 1000):
            return None
        total += group
    return total, None


def _indian(number: int) -> str:
    """32000 -> 32,000 and 250000 -> 2,50,000, as these documents group digits."""
    text = str(number)
    head, tail = text[:-3], text[-3:]
    head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return f"{head},{tail}" if head else tail


def _digits(run: dict, time: bool) -> str | None:
    words = [w for w in run["words"] if w not in MONTHS]
    counted = len(words) == 1 and words[0] in _AMBIGUOUS and run["after"] in _UNITS
    if not words or all(w[0].isdigit() for w in words) or not (_checkable(words) or counted):
        return None
    months = len(run["words"]) - len(words)
    if months and (months > 1 or not MONTHS.keys() & {run["words"][0], run["words"][-1]}):
        return None
    if any(w in ROMANISED for w in words) and any(w in MULTIPLIERS for w in words) \
            and not (run["after"] in _AFTER_ROMANISED and (run["after"] or run["ends_clause"])):
        return None
    if words[0] in MULTIPLIERS:
        return None
    if time and len(words) == 2 and words[0] in FRACTIONS and words[1] in VALUES:
        hour, kind = VALUES[words[1]], FRACTIONS[words[0]]
        if 1 <= hour <= 12:
            hour, minute = {"half": (hour, 30), "quarter": (hour, 15), "less": ((hour - 2) % 12 + 1, 45)}[kind]
            return f"{hour}:{minute:02d}"
        return None
    if time and len(words) == 1 and words[0] in WHOLES:
        return f"{int(WHOLES[words[0]])}:30"
    value = _value(words)
    if not value or value[1] or value[0] != int(value[0]) or value[0] < 0:
        return None
    number = int(value[0])
    if number < 100 and len(words) == 1 and words[0] in WHOLES:
        return None
    if any(w == "साढ़े" for w in words) and not any(w in MULTIPLIERS for w in words):
        return None
    year_like = 1900 <= number <= 2099 and number % 100 and (months or run["before"] in {"year", key("वर्ष"), key("सन"), key("सन्")})
    return str(number) if year_like else _indian(number)


def to_digits(reply: str, sources: list[str]) -> str:
    """The reply with its numbers in the digits 0-9, wherever the value is certain."""
    reply = spoken_clock(reply).translate(_DEVANAGARI_DIGITS)
    sources = [spoken_clock(text) for text in sources]
    # Whether साढ़े नौ is a time is read from the documents: the reply may have dropped "बजे".
    timed = {}
    for text in sources:
        for r in runs(text):
            timed.setdefault(tuple(r["words"]), set()).add(r["after"] in TIME_WORDS)
    for r in reversed(runs(reply)):
        time = r["after"] in TIME_WORDS or timed.get(tuple(r["words"])) == {True}
        shown = _digits(r, time)
        if shown is None:
            continue
        original = reply[r["start"]:r["end"]]
        months = [m for m in TOKEN.finditer(original) if key(m[0]) in MONTHS]
        if months:  # "इक्कीस अगस्त": only the number changes
            month = months[0]
            shown = f"{month[0]} {shown}" if month.start() == 0 else f"{shown} {month[0]}"
        reply = reply[:r["start"]] + shown + reply[r["end"]:]
    return reply


def _meanings(run: dict) -> set:
    """What a run stands for, so that "आठ" and "8", or "battis hazaar" and "बत्तीस हजार", are equal.

    Words that are not one clear number stand only for themselves.
    """
    months = tuple(MONTHS[w] for w in run["words"] if w in MONTHS)
    words = [w for w in run["words"] if w not in MONTHS]
    if len(words) == 1 and words[0][0].isdigit():
        number = words[0].removesuffix(":00")
        return {(float(number) if re.fullmatch(r"\d+(\.\d+)?", number) else number, months)}
    value = _value(words)
    if not value:
        return {(tuple(words), months)}
    number, fraction = value
    found = {(float(number + {"half": 0.5, "quarter": 0.25, "less": -0.25}.get(fraction, 0)), months)}
    if run["after"] in TIME_WORDS and (clock := _digits({**run, "words": words}, True)):
        found.add((clock, months))  # साढ़े नौ बजे is also 9:30
    return found


def not_copied(reply: str, sources: list[str]) -> list[str]:
    """Numbers and dates in the reply whose value no source has.

    A whole run must match: "सात हजार" is not "सात हजार पाँच सौ".
    """
    known = set().union(*(_meanings(r) for text in sources for r in runs(spoken_clock(text))))
    reply = spoken_clock(reply)
    return [reply[r["start"]:r["end"]] for r in runs(reply)
            if _checkable(r["words"]) and not _meanings(r) & known]
