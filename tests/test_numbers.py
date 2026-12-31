import pytest

from app.numbers import VALUES, key, not_copied, to_digits


@pytest.mark.parametrize("words, digits", [
    # Hindi amounts
    ("बत्तीस हजार रुपये", "32,000 रुपये"),
    ("बत्तीस हज़ार रुपये", "32,000 रुपये"),
    ("सात हजार पाँच सौ रुपये", "7,500 रुपये"),
    ("सात हजार पांच सौ", "7,500"),
    ("डेढ़ हजार रुपये", "1,500 रुपये"),
    ("डेढ़ लाख", "1,50,000"),
    ("ढाई हजार", "2,500"),
    ("ढाई सौ", "250"),
    ("सवा लाख", "1,25,000"),
    ("सवा दो हजार", "2,250"),
    ("पौने दो लाख", "1,75,000"),
    ("साढ़े सात हजार", "7,500"),
    ("साढ़े पाँच सौ", "550"),
    ("एक लाख साढ़े सात हजार", "1,07,500"),
    ("दो करोड़ पचास लाख", "2,50,00,000"),
    ("एक सौ", "100"),
    ("पचहत्तर रुपये", "75 रुपये"),
    ("इक्कीस अगस्त", "21 अगस्त"),
    ("32 हजार", "32,000"),
    ("सन् दो हजार पच्चीस", "सन् 2025"),  # a year has no comma
    ("दो हजार पच्चीस रुपये", "2,025 रुपये"),
    ("2.5 लाख", "2,50,000"),
    # Hindi times
    ("साढ़े नौ बजे", "9:30 बजे"),
    ("सवा आठ बजे", "8:15 बजे"),
    ("पौने छह बजे", "5:45 बजे"),
    ("पौने एक बजे", "12:45 बजे"),
    ("डेढ़ बजे", "1:30 बजे"),
    ("ढाई बजे", "2:30 बजे"),
    ("आठ बजे से नौ बजे तक", "8 बजे से 9 बजे तक"),
    # English
    ("thirty-two thousand rupees", "32,000 rupees"),
    ("two lakh fifty thousand rupees", "2,50,000 rupees"),
    ("twelve hundred rupees", "1,200 rupees"),
    ("five hundred and fifty students", "550 students"),
    ("one crore rupees", "1,00,00,000 rupees"),
    ("twenty five seats", "25 seats"),
    ("borrow four books for fourteen days", "borrow 4 books for 14 days"),
    ("3 lakh rupees", "3,00,000 rupees"),
    # Hinglish
    ("battis hazaar rupaye", "32,000 rupaye"),
    ("dedh lakh rupees", "1,50,000 rupees"),
    ("dhai hazar rupaye", "2,500 rupaye"),
    ("sawa lakh", "1,25,000"),
    ("saade teen hazaar hai", "3,500 hai"),
    ("saade nau baje", "9:30 baje"),
    ("paune chhe baje", "5:45 baje"),
    ("pachattar rupaye", "75 rupaye"),
    # Mixed, as answers come out
    ("Hostel ki fees बत्तीस हजार rupaye hai [1].", "Hostel ki fees 32,000 rupaye hai [1]."),
    ("The fee is डेढ़ हजार [2].", "The fee is 1,500 [2]."),
])
def test_converts_when_certain(words, digits):
    assert to_digits(words, [words]) == digits


@pytest.mark.parametrize("words", [
    "हजार रुपये", "हजारों रुपये", "दो तीन दिन", "दो-तीन हजार", "सौ प्रतिशत", "एक विद्यार्थी", "आप बता दो",
    "साढ़े नौ", "साढ़े नौ प्रतिशत", "पौने हजार", "साढ़े सात हजार पाँच सौ", "five hundred thousand",
    "between five hundred and six hundred", "one of the books", "do not enter", "sau baar",
    "ek sau pachchis rupaye", "a few thousand", "two million", "साढ़े तेरह बजे", "8:30", "32,000", "2025",
    "no numbers here",
])
def test_keeps_the_words_when_not_certain(words):
    assert to_digits(words, [words]) == words


def test_time_is_read_from_the_document_when_the_reply_drops_baje():
    source = ["मुख्य द्वार रात को साढ़े नौ बजे बंद हो जाता है।"]
    assert to_digits("The gate closes at साढ़े नौ [1].", source) == "The gate closes at 9:30 [1]."


def test_every_hindi_number_up_to_ninety_nine_is_known():
    assert set(range(100)) <= set(VALUES.values())
    assert (VALUES[key("बत्तीस")], VALUES[key("पचहत्तर")], VALUES[key("निन्यानवे")]) == (32, 75, 99)


SOURCE = ["वार्षिक फीस बत्तीस हजार रुपये है। अंतिम तिथि 15 July है। Course: BSc | Tuition fee: 18750",
          "बस पास सात हजार पाँच सौ रुपये। Deposit Rs. 2,500."]


SOURCE = ["वार्षिक फीस बत्तीस हजार रुपये है। अंतिम तिथि 15 July है। Course: BSc | Tuition fee: 18750",
          "बस पास सात हजार पाँच सौ रुपये। Deposit Rs. 2,500.",
          "रात का खाना आठ बजे से नौ बजे तक। गेट साढ़े नौ बजे बंद होता है। विलंब शुल्क ढाई सौ रुपये।"]


@pytest.mark.parametrize("reply", [
    "Fees बत्तीस हजार rupaye hai [1].", "बत्तीस हज़ार रुपये", "15 July तक [1]", "१५ July", "BSc fee 18750 [1]",
    "सात हजार पाँच सौ", "Deposit 2500", "कोई एक विद्यार्थी", "You may apply [2].",
    # the same value written another way
    "battis hazaar", "32,000 rupaye", "thirty-two thousand", "15 जुलाई", "July 15", "8 baje se 9 baje",
    "8:00 बजे", "9:30 बजे", "saade nau baje", "7,500", "saat hazaar paanch sau", "250 rupees", "dhai sau",
    "do hazaar paanch sau",
])
def test_same_value(reply):
    assert not_copied(reply, SOURCE) == []


@pytest.mark.parametrize("reply, wrong", [
    ("battar hazaar rupaye", ["hazaar"]),  # "battar" is no number at all; the "hazaar" gives it away
    ("72,000 rupaye", ["72,000"]),
    ("सात हजार रुपये", ["सात हजार"]),
    ("16 July", ["16 July"]),
    ("15 August", ["15 August"]),
    ("10:30 बजे", ["10:30"]),
    ("BSc fee 18,570", ["18,570"]),
    ("fee 2,05,000", ["2,05,000"]),
])
def test_different_value(reply, wrong):
    assert not_copied(reply, SOURCE) == wrong


@pytest.mark.parametrize("reply, shown", [
    ("शुल्क १८०० रुपये, अंतिम तिथि ३१ मार्च [1]", "शुल्क 1800 रुपये, अंतिम तिथि 31 मार्च [1]"),
    ("Registration closes at half past one.", "Registration closes at 1:30."),
    ("It opens at quarter to nine.", "It opens at 8:45."),
    ("Starts at eight thirty in the morning.", "Starts at 8:30 in the morning."),
    ("Leave is one month.", "Leave is 1 month."),
    ("आवेदन दो दिन में करें", "आवेदन 2 दिन में करें"),
    ("das din lagenge", "10 din lagenge"),
    ("Fee one hundred and eighty rupees.", "Fee 180 rupees."),
    ("form bhar do", "form bhar do"),
    ("Which one is it?", "Which one is it?"),
])
def test_digits_in_every_reply(reply, shown):
    assert to_digits(reply, [reply]) == shown


@pytest.mark.parametrize("source, reply, wrong", [
    ("closes at half past one", "closes at 1:30", []),
    ("opens at nine thirty", "opens at 9:30", []),
    ("closes at half past one", "closes at 2:30", ["2:30"]),
    ("शुल्क १८०० रुपये", "fee 1800", []),
])
def test_spoken_times_and_hindi_digits_keep_their_value(source, reply, wrong):
    assert not_copied(reply, [source]) == wrong
