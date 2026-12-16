"""Write the three synthetic L-2 CVs (fictional people, example.com, 555 numbers)."""
import sys
from pathlib import Path
from docx import Document

OUT = Path(sys.argv[1])

CVS = {
    "cv1-bsc-computer-science.docx": [
        ("h", "Alex Synthetic"),
        ("p", "alex.synthetic@example.com | +44 20 5555 0101 | Manchester, UK"),
        ("h2", "Summary"),
        ("p", "Backend developer with five years of Python experience building REST APIs."),
        ("h2", "Experience"),
        ("p", "Software Engineer, Example Widgets Ltd, 2021 - present. Built FastAPI services and PostgreSQL schemas."),
        ("p", "Junior Developer, Sample Systems Ltd, 2019 - 2021. Maintained Django applications."),
        ("h2", "Education"),
        ("p", "BSc (Hons) Computer Science, University of Northfield, 2016 - 2019. First Class."),
        ("h2", "Skills"),
        ("p", "Python, FastAPI, Django, PostgreSQL, Docker, Git"),
    ],
    "cv2-degree-no-subject.docx": [
        ("h", "Jordan Placeholder"),
        ("p", "jordan.placeholder@example.com | +44 161 555 0102 | Leeds, UK"),
        ("h2", "Summary"),
        ("p", "Operations coordinator with experience in scheduling and supplier management."),
        ("h2", "Experience"),
        ("p", "Operations Coordinator, Demo Logistics Ltd, 2018 - present. Managed weekly delivery schedules."),
        ("h2", "Education"),
        ("p", "Bachelor's degree, University of Southvale, 2014 - 2017."),
        ("h2", "Skills"),
        ("p", "Scheduling, Excel, supplier management, reporting"),
    ],
    "cv3-ordinary.docx": [
        ("h", "Sam Example"),
        ("p", "sam.example@example.com | +44 117 555 0103 | Bristol, UK"),
        ("h2", "Summary"),
        ("p", "Data analyst who turns operational data into clear dashboards."),
        ("h2", "Experience"),
        ("p", "Data Analyst, Fictional Retail plc, 2020 - present. Built SQL reports and Power BI dashboards."),
        ("p", "Analyst Intern, Mock Insights Ltd, 2019. Cleaned survey data with pandas."),
        ("h2", "Education"),
        ("p", "MSc Data Science, University of Eastbrook, 2019 - 2020."),
        ("p", "BA Economics, University of Westmoor, 2016 - 2019."),
        ("h2", "Certifications"),
        ("p", "Microsoft Certified: Power BI Data Analyst Associate"),
        ("h2", "Skills"),
        ("p", "SQL, Python, pandas, Power BI, Excel"),
    ],
}

for name, blocks in CVS.items():
    doc = Document()
    for kind, text in blocks:
        if kind == "h":
            doc.add_heading(text, level=0)
        elif kind == "h2":
            doc.add_heading(text, level=1)
        else:
            doc.add_paragraph(text)
    # Fixed core properties so the files are reproducible in content.
    doc.core_properties.author = "synthetic"
    doc.save(OUT / name)
    print("wrote", name)
