"""Made-up PDFs from subjects and layouts the first test files do not have. Used only for scoring.

    python eval/generic/make.py OUTPUT_FOLDER

Needs the Windows font Nirmala UI for Hindi.
"""
import sys
from pathlib import Path

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont

FONTS = Path("C:/Windows/Fonts")


def new() -> FPDF:
    pdf = FPDF()
    pdf.add_font("nirmala", "", str(FONTS / "Nirmala.ttf"))
    pdf.add_font("nirmala", "B", str(FONTS / "NirmalaB.ttf"))
    pdf.add_page()
    return pdf


def heading(pdf, text):
    pdf.ln(3)
    pdf.set_font("nirmala", "B", 14)
    pdf.multi_cell(0, 9, text, new_x="LMARGIN", new_y="NEXT")


def para(pdf, text):
    pdf.set_font("nirmala", "", 11)
    pdf.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")


def table(pdf, rows):
    pdf.set_font("nirmala", "", 11)
    with pdf.table() as t:
        for row in rows:
            t.row(row)


def hospital(path):
    pdf = new()
    heading(pdf, "Patient information")
    para(pdf, "Visiting hours in the general ward are from four to six in the evening. Only two visitors may "
              "sit with a patient. The pharmacy stays open all night. A wheelchair can be borrowed at the "
              "front desk against a deposit of 500 rupees. Outpatient registration closes at half past one. "
              "A duplicate discharge summary costs one hundred and twenty rupees. Smoking is not allowed "
              "anywhere on the campus. The blood bank is on the second floor. Parking for a car is 40 rupees "
              "for the first three hours. Meals for attendants are served in the basement canteen.")
    heading(pdf, "Consultation charges")
    table(pdf, [["Department", "New patient", "Follow-up"], ["Cardiology", "900", "500"],
                ["Orthopaedics", "700", "400"], ["Dermatology", "600", "350"], ["Paediatrics", "550", "300"],
                ["Neurology", "1100", "650"]])
    pdf.add_page()
    heading(pdf, "Before a surgery")
    for item in ("Do not eat for eight hours before the operation.",
                 "Bring all earlier test reports and a photo identity card.",
                 "An adult relative must sign the consent form.",
                 "Pay an advance of fifteen thousand rupees at the billing counter.",
                 "Remove jewellery and contact lenses."):
        para(pdf, "- " + item)
    heading(pdf, "Ambulance")
    para(pdf, "The ambulance can be called at extension 108. Within the city it costs 800 rupees. "
              "Outside the city it is charged at eighteen rupees per kilometre.")
    heading(pdf, "Medical records")
    para(pdf, "Records are kept for seven years. A copy is issued within five working days of a written "
              "request. Only the patient or a person with a signed letter may collect it.")
    pdf.output(str(path))


def company(path):
    pdf = new()
    heading(pdf, "Staff questions and answers")
    for question, reply in (
            ("How many days of casual leave do I get?", "Every employee gets twelve days of casual leave a year."),
            ("When is salary paid?", "Salary is paid on the last working day of each month."),
            ("How long is the notice period?", "The notice period is sixty days for permanent staff."),
            ("Can I work from home?", "Up to two days a week, with the manager's approval."),
            ("What is the meal allowance?", "The meal allowance is 2,200 rupees a month.")):
        para(pdf, "Q: " + question)
        para(pdf, "A: " + reply)
        pdf.ln(2)
    pdf.add_page()
    left = ["Travel rules", "Train travel is paid in second AC.", "A hotel may cost up to 3500 rupees a night.",
            "Daily food allowance on tour is 600 rupees.", "Claims must be filed within fifteen days.",
            "Air travel needs approval from the director."]
    right = ["Laptop rules", "A laptop is replaced every four years.", "Report a lost laptop within 24 hours.",
             "Personal software may not be installed.", "The help desk opens at nine thirty.",
             "Passwords must be changed every ninety days."]
    for x, column in ((10, left), (110, right)):
        y = 20
        for n, text in enumerate(column):
            pdf.set_font("nirmala", "B" if n == 0 else "", 13 if n == 0 else 11)
            pdf.set_xy(x, y)
            pdf.multi_cell(85, 6, text)
            y = pdf.get_y() + 2
    pdf.output(str(path))


def government(path):
    pdf = new()
    heading(pdf, "नगर कार्यालय सूचना")
    para(pdf, "कार्यालय सुबह दस बजे खुलता है और शाम पाँच बजे बंद होता है। दूसरे शनिवार को अवकाश रहता है। "
              "जन्म प्रमाण पत्र का शुल्क पचास रुपये है। प्रमाण पत्र सात दिन में मिलता है। "
              "नए पानी कनेक्शन के लिए दो हजार तीन सौ रुपये जमा करने होते हैं। कुत्ता पंजीकरण का शुल्क "
              "डेढ़ सौ रुपये है। शिकायत का उत्तर पंद्रह दिन के भीतर दिया जाता है। सामुदायिक भवन का "
              "किराया साढ़े चार हजार रुपये प्रति दिन है। कचरा गाड़ी रोज़ सुबह सात बजे आती है।")
    heading(pdf, "कर और अंतिम तिथियाँ")
    table(pdf, [["सेवा", "शुल्क", "अंतिम तिथि"], ["संपत्ति कर", "१८००", "३१ मार्च"],
                ["व्यापार लाइसेंस", "२५००", "३० जून"], ["ठेला पंजीकरण", "३००", "१५ अगस्त"]])
    heading(pdf, "आवश्यक दस्तावेज़")
    para(pdf, "विवाह पंजीकरण के लिए दोनों पक्षों का पहचान पत्र, निवास प्रमाण और तीन गवाह चाहिए।")
    pdf.output(str(path))


def mixed(path):
    pdf = new()
    heading(pdf, "Gym and club rules / जिम और क्लब के नियम")
    para(pdf, "Membership for one year costs nine thousand rupees. एक महीने की सदस्यता बारह सौ रुपये की है। "
              "The swimming pool is closed on Mondays. तैराकी की कक्षा सुबह छह बजे शुरू होती है। "
              "Guests pay 250 rupees per visit. लॉकर की जमा राशि चार सौ रुपये है। "
              "A lost membership card is replaced for 75 rupees.")
    pdf.output(str(path))


def scanned(path):
    image = Image.new("L", (1240, 1754), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(FONTS / "arial.ttf"), 30)
    lines = ["Vaccination camp notice", "", "The camp will be held on 12 February at the community hall.",
             "Children below five years are vaccinated free of charge.",
             "Adults pay one hundred and eighty rupees for the flu vaccine.",
             "Registration starts at eight thirty in the morning.",
             "Carry your earlier vaccination card.",
             "The camp closes at three in the afternoon."]
    for n, text in enumerate(lines):
        draw.text((110, 130 + n * 70), text, font=font, fill=0)
    pdf = FPDF()
    pdf.add_page()
    pdf.image(image, x=0, y=0, w=210)
    pdf.output(str(path))


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for name, build in (("hospital.pdf", hospital), ("company.pdf", company), ("government.pdf", government),
                        ("club mixed.pdf", mixed), ("camp scanned.pdf", scanned)):
        build(out / name)
        print(out / name)
