import pytest

from app.language import detect


@pytest.mark.parametrize("language, question", [
    ("English", "Where can I park my bicycle?"),
    ("English", "Tell me the date of the annual function."),
    ("English", "Is the lab open to all students on Sunday?"),
    ("Hindi", "प्रयोगशाला कब खुलती है?"),
    ("Hindi", "BSc की कक्षा कब शुरू होगी?"),
    ("Hinglish", "Lab kab khulti hai?"),
    ("Hinglish", "Cycle parking kahan milegi"),
    ("Hinglish", "ID card ke liye kya karna hoga?"),
])
def test_detect(language, question):
    assert detect(question) == language
