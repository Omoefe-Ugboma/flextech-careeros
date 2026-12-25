"""The fictional people, organisations and history of the showcase dataset.

Data only; scripts/seed_showcase.py turns it into records. Everyone and
everything here is invented. Addresses use demo.example.com (reserved,
cannot receive email) and phone numbers use Ofcom's range for drama.

``day`` values count back from the day the command runs (0 = that day),
so the charts always show recent weeks.
"""

from __future__ import annotations

DOMAIN = "demo.example.com"

ORGANIZATIONS = {
    "harbourline": {
        "name": "Harbourline Freight Systems (Demo)",
        "email": f"careers@harbourline.{DOMAIN}",
        "website": f"https://harbourline.{DOMAIN}",
        "phone": "01632 960101",
        "description": (
            "Fictional company for the CareerOS demonstration. Harbourline builds booking and tracking software "
            "for small ports and hauliers. Its 60-person team is based in Bristol, with engineers across the UK."
        ),
        "day": 70,
        "invite": f"ruth.pellingbrook@harbourline.{DOMAIN}",
    },
    "meadowgate": {
        "name": "Meadowgate Community Health (Demo)",
        "email": f"careers@meadowgate.{DOMAIN}",
        "website": f"https://meadowgate.{DOMAIN}",
        "phone": "01632 960102",
        "description": (
            "Fictional organisation for the CareerOS demonstration. Meadowgate runs community nursing and "
            "rehabilitation services around Leeds, supported by a small digital and data team."
        ),
        "day": 64,
        "invite": f"owen.larkhill@meadowgate.{DOMAIN}",
    },
    "copperfinch": {
        "name": "Copperfinch Home & Garden (Demo)",
        "email": f"careers@copperfinch.{DOMAIN}",
        "website": f"https://copperfinch.{DOMAIN}",
        "phone": "01632 960103",
        "description": (
            "Fictional company for the CareerOS demonstration. Copperfinch sells furniture and garden products "
            "online and from nine shops, with its head office and design studio in Manchester."
        ),
        "day": 58,
        "invite": f"tessa.wrenbury@copperfinch.{DOMAIN}",
    },
}

STAFF = {
    "helena": ("Helena Crosswaite", f"helena.crosswaite@harbourline.{DOMAIN}", "harbourline", "company_admin"),
    "idris": ("Idris Fenmoor", f"idris.fenmoor@harbourline.{DOMAIN}", "harbourline", "recruiter"),
    "naomi": ("Naomi Achterfeld", f"naomi.achterfeld@harbourline.{DOMAIN}", "harbourline", "recruiter"),
    "rosalind": ("Rosalind Tembrook", f"rosalind.tembrook@meadowgate.{DOMAIN}", "meadowgate", "company_admin"),
    "gareth": ("Gareth Okonsby", f"gareth.okonsby@meadowgate.{DOMAIN}", "meadowgate", "recruiter"),
    "marcus": ("Marcus Thistleby", f"marcus.thistleby@copperfinch.{DOMAIN}", "copperfinch", "company_admin"),
    "leila": ("Leila Stanmarsh", f"leila.stanmarsh@copperfinch.{DOMAIN}", "copperfinch", "recruiter"),
}

JOBS = {
    "senior-backend": {
        "org": "harbourline",
        "by": "idris",
        "day": 40,
        "title": "Senior Backend Engineer",
        "location": "Bristol, UK (hybrid)",
        "employment_type": "Full-time, permanent",
        "about": (
            "Our booking platform handles berth reservations for 40 small ports. You will lead the design of the "
            "services behind it and help three other engineers grow."
        ),
        "responsibilities": [
            "Design and build REST APIs for berth booking and freight tracking",
            "Improve the speed and reliability of our PostgreSQL databases",
            "Review code and mentor two mid-level engineers",
            "Take part in a one-in-six on-call rota",
        ],
        "required": ["Python", "FastAPI", "PostgreSQL", "Docker", "REST APIs"],
        "preferred": ["Kubernetes", "AWS"],
        "qualifications": ["Bachelor's degree in Computer Science or equivalent experience"],
        "experience": "At least 5 years of backend development experience",
    },
    "platform-reliability": {
        "org": "harbourline",
        "by": "naomi",
        "day": 22,
        "title": "Platform Reliability Engineer",
        "location": "Remote, UK",
        "employment_type": "Contract, 6 months",
        "about": "A six-month contract to move our services to Kubernetes and give the team better monitoring.",
        "responsibilities": [
            "Move eight services from virtual machines to Kubernetes",
            "Write Terraform modules for our AWS accounts",
            "Set up dashboards and alerts that engineers trust",
        ],
        "required": ["Docker", "Kubernetes", "AWS", "Terraform", "Python"],
        "preferred": ["Prometheus", "PostgreSQL"],
        "qualifications": [],
        "experience": "3 years of infrastructure or backend engineering experience",
    },
    "junior-developer": {
        "org": "harbourline",
        "by": "idris",
        "day": 17,
        "title": "Junior Software Developer",
        "location": "Bristol, UK",
        "employment_type": "Full-time, permanent",
        "about": "A first or second job in software, with a named mentor and a training day every fortnight.",
        "responsibilities": [
            "Fix bugs and build small features in our web application",
            "Write automated tests for the code you change",
            "Join customer calls to learn how ports use the product",
        ],
        "required": ["Python", "JavaScript", "Git"],
        "preferred": ["React", "SQL"],
        "qualifications": ["Bachelor's degree in Computer Science or equivalent experience"],
        "experience": None,
    },
    "operations-analyst": {
        "org": "harbourline",
        "by": "naomi",
        "day": 36,
        "title": "Operations Data Analyst",
        "location": "Bristol, UK (hybrid)",
        "employment_type": "Full-time, permanent",
        "about": "You will show port managers where time is lost between a ship arriving and its freight leaving.",
        "responsibilities": [
            "Build Power BI dashboards on berth use and turnaround times",
            "Write and maintain SQL models in our reporting database",
            "Present monthly findings to port managers",
        ],
        "required": ["SQL", "Power BI", "Excel", "Data visualisation"],
        "preferred": ["Python", "dbt"],
        "qualifications": ["Bachelor's degree in a numerate subject preferred"],
        "experience": "2 years of data analysis experience",
    },
    "engineering-manager": {
        "org": "harbourline",
        "by": "helena",
        "day": 2,
        "status": "draft",
        "title": "Engineering Manager",
        "location": "Bristol, UK (hybrid)",
        "employment_type": "Full-time, permanent",
        "about": "Lead a team of seven engineers building our freight tracking products.",
        "responsibilities": [
            "Lead, coach and hire for a team of seven engineers",
            "Plan delivery with the product manager each quarter",
        ],
        "required": ["People management", "Python", "Agile delivery"],
        "preferred": ["AWS"],
        "qualifications": [],
        "experience": "2 years of engineering management experience",
    },
    "community-nurse": {
        "org": "meadowgate",
        "by": "gareth",
        "day": 38,
        "title": "Registered Nurse, Community Care",
        "location": "Leeds, UK",
        "employment_type": "Part-time, 30 hours a week",
        "about": "Visit patients at home across north Leeds, with a caseload planned so that no visit is rushed.",
        "responsibilities": [
            "Assess, plan and deliver nursing care in patients' homes",
            "Provide wound care and administer medication safely",
            "Keep accurate electronic patient records",
            "Work with GPs, therapists and families on discharge plans",
        ],
        "required": [
            "Wound care",
            "Medication administration",
            "Care planning",
            "Electronic patient records",
            "Lone working",
        ],
        "preferred": ["Phlebotomy", "Palliative care"],
        "qualifications": ["Bachelor's degree in Nursing"],
        "experience": "2 years of nursing experience",
    },
    "clinical-lead": {
        "org": "meadowgate",
        "by": "rosalind",
        "day": 33,
        "title": "Clinical Team Lead",
        "location": "Leeds, UK",
        "employment_type": "Full-time, permanent",
        "about": "Lead a community nursing team of twelve and keep care safe, kind and well organised.",
        "responsibilities": [
            "Supervise and roster a team of twelve community nurses",
            "Lead clinical audits and act on what they show",
            "Handle complaints and safeguarding concerns",
        ],
        "required": ["Team leadership", "Clinical audit", "Safeguarding", "Care planning", "Staff rostering"],
        "preferred": ["Quality improvement"],
        "qualifications": ["Bachelor's degree in Nursing"],
        "experience": "8 years of nursing experience",
    },
    "health-analyst": {
        "org": "meadowgate",
        "by": "gareth",
        "day": 25,
        "title": "Health Data Analyst",
        "location": "Leeds, UK (hybrid)",
        "employment_type": "Fixed-term, 12 months",
        "about": "Turn visit and waiting-time data into reports that community teams can use the same week.",
        "responsibilities": [
            "Report weekly on waiting times and missed visits",
            "Check the quality of data coming from patient record systems",
            "Explain findings to clinical teams in plain English",
        ],
        "required": ["SQL", "Python", "Power BI", "Data quality", "Healthcare data"],
        "preferred": ["R"],
        "qualifications": ["Bachelor's degree in Statistics or a related subject"],
        "experience": "3 years of data analysis experience",
    },
    "integration-engineer": {
        "org": "meadowgate",
        "by": "rosalind",
        "day": 45,
        "title": "Integration Engineer",
        "location": "Remote, UK",
        "employment_type": "Full-time, permanent",
        "about": "Connect our visit-planning app with patient record systems, safely and reliably.",
        "responsibilities": [
            "Build Python services that exchange data with patient record systems",
            "Design REST APIs that suppliers can use",
            "Document data flows for our information governance team",
        ],
        "required": ["Python", "REST APIs", "SQL", "HL7 FHIR"],
        "preferred": ["Docker", "Healthcare data"],
        "qualifications": [],
        "experience": "4 years of backend or integration development experience",
    },
    "patient-services": {
        "org": "meadowgate",
        "by": "gareth",
        "day": 60,
        "status": "archived",
        "title": "Patient Services Coordinator",
        "location": "Leeds, UK",
        "employment_type": "Part-time, 20 hours a week",
        "about": "The first voice patients hear when they call. This vacancy has been filled.",
        "responsibilities": ["Answer calls and book home visits", "Update appointment records"],
        "required": ["Customer service", "Appointment booking"],
        "preferred": [],
        "qualifications": [],
        "experience": None,
    },
    "product-designer": {
        "org": "copperfinch",
        "by": "leila",
        "day": 30,
        "title": "Product Designer",
        "location": "Manchester, UK (hybrid)",
        "employment_type": "Full-time, permanent",
        "about": "Own the design of our online shop, from finding a garden table to getting it delivered.",
        "responsibilities": [
            "Design and test the shopping journey on mobile and desktop",
            "Run usability tests with customers every month",
            "Look after the design system with two front-end developers",
        ],
        "required": [
            "Figma",
            "User research",
            "Prototyping",
            "Design systems",
            "Accessibility",
            "Stakeholder management",
        ],
        "preferred": ["HTML", "CSS"],
        "qualifications": [],
        "experience": "4 years of product or UX design experience",
    },
    "ux-researcher": {
        "org": "copperfinch",
        "by": "leila",
        "day": 16,
        "title": "UX Researcher",
        "location": "Remote, UK",
        "employment_type": "Contract, 4 months",
        "about": "A short contract to find out why customers abandon large orders, and what would help them.",
        "responsibilities": [
            "Plan and run interviews and usability tests",
            "Combine survey results with web analytics",
            "Present clear recommendations to product and store teams",
        ],
        "required": ["User research", "Usability testing", "Survey design", "Stakeholder management"],
        "preferred": ["Google Analytics", "Figma"],
        "qualifications": [],
        "experience": "3 years of research or design experience",
    },
    "marketing-manager": {
        "org": "copperfinch",
        "by": "marcus",
        "day": 34,
        "title": "Digital Marketing Manager",
        "location": "Manchester, UK (hybrid)",
        "employment_type": "Full-time, permanent",
        "about": "Lead online marketing for our spring and summer ranges with a team of three.",
        "responsibilities": [
            "Plan and run paid search and social campaigns",
            "Manage a yearly budget of £400,000 and report on its return",
            "Lead a team of three marketing executives",
        ],
        "required": ["SEO", "Google Ads", "Google Analytics", "Budget management", "Team leadership"],
        "preferred": ["Email marketing", "SQL"],
        "qualifications": ["Bachelor's degree in Marketing or equivalent experience"],
        "experience": "5 years of digital marketing experience",
    },
    "crm-specialist": {
        "org": "copperfinch",
        "by": "leila",
        "day": 13,
        "title": "CRM and Email Marketing Specialist",
        "location": "Remote, UK",
        "employment_type": "Part-time, 24 hours a week",
        "about": "Look after the emails 200,000 fictional customers have asked to receive, and make them worth opening.",
        "responsibilities": [
            "Plan, build and test weekly email campaigns",
            "Divide customers into useful groups using purchase data",
            "Report on opens, orders and unsubscribes",
        ],
        "required": ["Email marketing", "Customer segmentation", "A/B testing", "Excel", "HTML"],
        "preferred": ["SQL"],
        "qualifications": [],
        "experience": "2 years of marketing or customer data experience",
    },
    "ecommerce-backend": {
        "org": "copperfinch",
        "by": "marcus",
        "day": 27,
        "title": "E-commerce Backend Developer",
        "location": "Manchester, UK (hybrid)",
        "employment_type": "Full-time, permanent",
        "about": "Build the services behind our basket, stock and delivery booking.",
        "responsibilities": [
            "Build Python services for stock levels and delivery slots",
            "Connect the shop to payment and courier providers",
            "Keep the site fast during the spring sale",
        ],
        "required": ["Python", "Django", "PostgreSQL", "REST APIs", "Redis"],
        "preferred": ["Docker", "React"],
        "qualifications": [],
        "experience": "3 years of backend development experience",
    },
}

# ``cvs`` run oldest first. result: approved (the last approved one is
# active), pending (awaiting review), unreadable, or ai_failed.
CANDIDATES = {
    "amara": {
        "cv": {
            "full_name": "Amara Vossbury",
            "email": f"amara.vossbury@{DOMAIN}",
            "phone": "07700 900101",
            "location": "Bristol, UK",
            "professional_headline": "Backend engineer, Python and PostgreSQL",
            "professional_summary": (
                "Backend engineer with eight years of experience building Python services for logistics and "
                "payments. Enjoys making slow systems fast and helping newer engineers grow."
            ),
            "skills": [
                "Python",
                "FastAPI",
                "Django",
                "PostgreSQL",
                "Docker",
                "REST APIs",
                "Redis",
                "AWS",
                "SQL",
                "Git",
            ],
            "work_experience": [
                {
                    "job_title": "Senior Software Engineer",
                    "company": "Tidewell Parcels",
                    "location": "Bristol",
                    "start_date": "Mar 2021",
                    "end_date": "Present",
                    "responsibilities": [
                        "Led the redesign of a parcel tracking API in FastAPI that serves 3 million requests a day",
                        "Cut the slowest PostgreSQL queries from 900 ms to 60 ms by redesigning indexes",
                        "Packaged 12 services with Docker and moved them to AWS",
                        "Mentored three junior engineers through their first year",
                    ],
                },
                {
                    "job_title": "Software Engineer",
                    "company": "Larkspur Payments",
                    "location": "Bath",
                    "start_date": "Sep 2018",
                    "end_date": "Feb 2021",
                    "responsibilities": [
                        "Built Django services that reconciled card payments every night",
                        "Wrote Python integrations and REST APIs for six banking partners",
                    ],
                },
            ],
            "education": [
                {
                    "institution": "University of Northfield",
                    "qualification": "BSc (Hons) Computer Science",
                    "field_of_study": "Computer Science",
                    "start_date": "2015",
                    "end_date": "2018",
                }
            ],
            "projects": [
                {
                    "name": "Tide Times",
                    "description": "Open-source tide forecast service for small boat owners",
                    "technologies": ["Python", "Redis"],
                }
            ],
            "certifications": [
                {
                    "name": "Cloud Practitioner Certificate",
                    "issuing_organization": "Northfield Training Institute",
                    "date_obtained": "2022",
                }
            ],
        },
        "cvs": [("Amara-Vossbury-CV-2024.docx", "approved", 55), ("Amara-Vossbury-CV.docx", "approved", 29)],
        "sections": ("skills", "education", "experience", "certifications", "projects"),
        "languages": [("English", "native"), ("German", "conversational")],
        "links": [("Portfolio", f"https://amara-vossbury.{DOMAIN}")],
        "preferences": {
            "target_roles": ["Senior Backend Engineer", "Platform Engineer"],
            "preferred_locations": ["Bristol", "Remote"],
            "work_arrangements": ["hybrid", "remote"],
            "employment_types": ["full_time", "contract"],
            "seniority": "senior",
            "notice_period": "2 months",
        },
        "day": 56,
        "matches": [
            ("senior-backend", 28),
            ("integration-engineer", 28),
            ("ecommerce-backend", 20),
            ("operations-analyst", 18),
            ("platform-reliability", 10),
            ("health-analyst", 4),
        ],
        "saved": ["senior-backend", "platform-reliability", "ecommerce-backend"],
    },
    "tomasz": {
        "cv": {
            "full_name": "Tomasz Ellerwick",
            "email": f"tomasz.ellerwick@{DOMAIN}",
            "phone": "07700 900102",
            "location": "Leeds, UK",
            "professional_headline": "Data analyst who explains numbers clearly",
            "professional_summary": (
                "Data analyst with five years of experience in transport and retail. Turns messy operational data "
                "into dashboards that managers use every week."
            ),
            "skills": ["SQL", "Power BI", "Excel", "Data visualisation", "Python", "Data quality", "A/B testing"],
            "work_experience": [
                {
                    "job_title": "Data Analyst",
                    "company": "Fernhollow Buses",
                    "location": "Leeds",
                    "start_date": "Jun 2023",
                    "end_date": "Present",
                    "responsibilities": [
                        "Built Power BI dashboards on punctuality used by 14 depot managers",
                        "Wrote SQL models that replaced 30 separate spreadsheets",
                        "Introduced data quality checks that halved reporting errors",
                    ],
                },
                {
                    "job_title": "Junior Data Analyst",
                    "company": "Quillmarket Stores",
                    "location": "Wakefield",
                    "start_date": "Aug 2021",
                    "end_date": "May 2023",
                    "responsibilities": [
                        "Prepared weekly sales reports in Excel for 25 shops",
                        "Measured A/B testing results for the online shop using Python",
                    ],
                },
            ],
            "education": [
                {
                    "institution": "University of Eastmoor",
                    "qualification": "BSc (Hons) Statistics",
                    "field_of_study": "Statistics",
                    "start_date": "2018",
                    "end_date": "2021",
                }
            ],
            "projects": [],
            "certifications": [
                {
                    "name": "Business Intelligence Certificate",
                    "issuing_organization": "Eastmoor Training Institute",
                    "date_obtained": "2023",
                }
            ],
        },
        "cvs": [("Tomasz-Ellerwick-CV.docx", "approved", 27), ("Tomasz-Ellerwick-CV-health.docx", "ai_failed", 6)],
        "sections": ("skills", "education", "experience", "certifications"),
        "languages": [("English", "fluent"), ("Polish", "native")],
        "links": [],
        "preferences": {
            "target_roles": ["Data Analyst"],
            "preferred_locations": ["Leeds", "Bristol"],
            "work_arrangements": ["hybrid"],
            "employment_types": ["full_time"],
            "seniority": "mid",
            "open_to_relocation": True,
        },
        "day": 30,
        "matches": [
            ("operations-analyst", 26),
            ("health-analyst", 23),
            ("crm-specialist", 11),
            ("junior-developer", 11),
            ("marketing-manager", 5),
        ],
        "saved": ["operations-analyst", "health-analyst"],
    },
    "priya": {
        "cv": {
            "full_name": "Priya Lindenholt",
            "email": f"priya.lindenholt@{DOMAIN}",
            "phone": "07700 900103",
            "location": "Manchester, UK",
            "professional_headline": "Product designer focused on accessible services",
            "professional_summary": (
                "Product designer with six years of experience in public services and retail. Starts with research, "
                "tests early and designs for everyone."
            ),
            "skills": [
                "Figma",
                "User research",
                "Prototyping",
                "Design systems",
                "Accessibility",
                "Usability testing",
                "HTML",
                "CSS",
            ],
            "work_experience": [
                {
                    "job_title": "Product Designer",
                    "company": "Bramblegate Digital",
                    "location": "Manchester",
                    "start_date": "Jan 2022",
                    "end_date": "Present",
                    "responsibilities": [
                        "Redesigned a council housing application, raising completion from 54% to 81%",
                        "Created design systems in Figma used by four product teams",
                        "Ran accessibility reviews with people who use screen readers",
                    ],
                },
                {
                    "job_title": "UX Designer",
                    "company": "Osterly Interiors",
                    "location": "Stockport",
                    "start_date": "Jul 2020",
                    "end_date": "Dec 2021",
                    "responsibilities": [
                        "Planned user research and prototyping for a room-planning tool",
                        "Led usability testing with 40 customers over six months",
                    ],
                },
            ],
            "education": [
                {
                    "institution": "Westmere School of Art",
                    "qualification": "BA (Hons) Graphic Design",
                    "field_of_study": "Graphic Design",
                    "start_date": "2017",
                    "end_date": "2020",
                }
            ],
            "projects": [
                {
                    "name": "Clear Forms",
                    "description": "A free library of accessible form patterns",
                    "technologies": ["HTML", "CSS"],
                }
            ],
            "certifications": [],
        },
        "cvs": [("Priya-Lindenholt-CV.docx", "approved", 24), ("Priya-Lindenholt-CV-research.docx", "pending", 3)],
        "sections": ("skills", "education", "experience", "projects"),
        "languages": [("English", "native"), ("Swedish", "professional")],
        "links": [("Portfolio", f"https://priya-lindenholt.{DOMAIN}")],
        "preferences": {
            "target_roles": ["Product Designer", "UX Researcher"],
            "preferred_locations": ["Manchester"],
            "work_arrangements": ["hybrid", "remote"],
            "employment_types": ["full_time"],
            "seniority": "mid",
        },
        "day": 26,
        "matches": [
            ("product-designer", 23),
            ("ux-researcher", 14),
            ("marketing-manager", 14),
            ("crm-specialist", 9),
        ],
        "saved": ["product-designer", "ux-researcher"],
    },
    "callum": {
        "cv": {
            "full_name": "Callum Adebrook",
            "email": f"callum.adebrook@{DOMAIN}",
            "phone": "07700 900104",
            "location": "Harrogate, UK",
            "professional_headline": "Registered nurse, surgical and community care",
            "professional_summary": (
                "Registered nurse with five years of experience on surgical wards and in the community. Known for "
                "calm care, careful records and good discharge planning."
            ),
            "skills": [
                "Wound care",
                "Medication administration",
                "Care planning",
                "Electronic patient records",
                "Phlebotomy",
                "Safeguarding",
            ],
            "work_experience": [
                {
                    "job_title": "Staff Nurse, Surgical Ward",
                    "company": "Ashcombe Vale Hospital",
                    "location": "Harrogate",
                    "start_date": "Oct 2022",
                    "end_date": "Present",
                    "responsibilities": [
                        "Provide wound care and medication administration for up to eight patients a shift",
                        "Lead care planning meetings before patients go home",
                        "Train new starters to use electronic patient records",
                    ],
                },
                {
                    "job_title": "Community Nurse",
                    "company": "Rowanfield Care Trust",
                    "location": "York",
                    "start_date": "Sep 2021",
                    "end_date": "Sep 2022",
                    "responsibilities": [
                        "Visited 12 patients a day at home for nursing care and phlebotomy",
                        "Raised safeguarding concerns and followed them through",
                    ],
                },
            ],
            "education": [
                {
                    "institution": "University of Eastmoor",
                    "qualification": "BSc (Hons) Adult Nursing",
                    "field_of_study": "Nursing",
                    "start_date": "2018",
                    "end_date": "2021",
                }
            ],
            "projects": [],
            "certifications": [
                {
                    "name": "Advanced Wound Management",
                    "issuing_organization": "Eastmoor Training Institute",
                    "date_obtained": "2024",
                }
            ],
        },
        "cvs": [("Callum-Adebrook-CV.docx", "approved", 25)],
        "sections": ("skills", "education", "certifications"),
        "languages": [],
        "links": [],
        "preferences": {
            "target_roles": ["Community Nurse"],
            "preferred_locations": ["Leeds", "Harrogate"],
            "work_arrangements": ["onsite"],
            "employment_types": ["part_time", "full_time"],
        },
        "day": 27,
        "matches": [
            ("community-nurse", 24),
            ("clinical-lead", 24),
            ("health-analyst", 13),
            ("marketing-manager", 13),
        ],
        "saved": ["community-nurse", "clinical-lead"],
    },
    "sofia": {
        "cv": {
            "full_name": "Sofia Marchwell",
            "email": f"sofia.marchwell@{DOMAIN}",
            "phone": "07700 900105",
            "location": "Salford, UK",
            "professional_headline": "Digital marketing lead for retail brands",
            "professional_summary": (
                "Digital marketer with seven years of experience in online retail. Plans campaigns around evidence "
                "and explains clearly what a budget achieved."
            ),
            "skills": [
                "SEO",
                "Google Ads",
                "Google Analytics",
                "Email marketing",
                "Customer segmentation",
                "Budget management",
                "Excel",
            ],
            "work_experience": [
                {
                    "job_title": "Digital Marketing Lead",
                    "company": "Hazelcourt Outdoors",
                    "location": "Manchester",
                    "start_date": "Apr 2022",
                    "end_date": "Present",
                    "responsibilities": [
                        "Raised visits from search by 65% in 18 months through SEO and better product pages",
                        "Ran Google Ads campaigns with budget management of £250,000 a year",
                        "Rebuilt email marketing around customer segmentation, doubling orders per email",
                    ],
                },
                {
                    "job_title": "Marketing Executive",
                    "company": "Pinemoor Books",
                    "location": "Sheffield",
                    "start_date": "Aug 2019",
                    "end_date": "Mar 2022",
                    "responsibilities": [
                        "Reported on campaigns each month using Google Analytics and Excel",
                        "Wrote and scheduled a weekly newsletter for 40,000 readers",
                    ],
                },
            ],
            "education": [
                {
                    "institution": "University of Northfield",
                    "qualification": "BA (Hons) Marketing",
                    "field_of_study": "Marketing",
                    "start_date": "2016",
                    "end_date": "2019",
                }
            ],
            "projects": [],
            "certifications": [],
        },
        "cvs": [("Sofia-Marchwell-CV-scan.docx", "unreadable", 22), ("Sofia-Marchwell-CV.docx", "approved", 21)],
        "sections": ("experience",),
        "languages": [("English", "native"), ("Italian", "fluent")],
        "links": [],
        "preferences": None,
        "day": 23,
        "matches": [
            ("marketing-manager", 20),
            ("crm-specialist", 12),
            ("ux-researcher", 12),
            ("operations-analyst", 8),
            ("product-designer", 1),
        ],
        "saved": ["marketing-manager", "crm-specialist"],
    },
    # New to the platform on purpose: shows the first steps and the CV
    # review screen instead of a full history.
    "jonah": {
        "cv": {
            "full_name": "Jonah Whitlowe",
            "email": f"jonah.whitlowe@{DOMAIN}",
            "phone": "07700 900106",
            "location": "Cardiff, UK",
            "professional_headline": "Computing graduate looking for a first developer job",
            "professional_summary": "Recent computing graduate with a year of part-time IT support experience.",
            "skills": ["Python", "JavaScript", "Git", "SQL"],
            "work_experience": [
                {
                    "job_title": "IT Support Assistant",
                    "company": "Llanfair Hill College",
                    "location": "Cardiff",
                    "start_date": "Sep 2025",
                    "end_date": "Present",
                    "responsibilities": ["Answer 20 support requests a day from students and staff"],
                }
            ],
            "education": [
                {
                    "institution": "University of Eastmoor",
                    "qualification": "BSc (Hons) Computing",
                    "field_of_study": "Computing",
                    "start_date": "2023",
                    "end_date": "2026",
                }
            ],
            "projects": [
                {
                    "name": "Revision Buddy",
                    "description": "A flashcard web app built for a final-year project",
                    "technologies": ["JavaScript", "Python"],
                }
            ],
            "certifications": [],
        },
        "cvs": [("Jonah-Whitlowe-photo.docx", "unreadable", 2), ("Jonah-Whitlowe-CV.docx", "pending", 1)],
        "sections": (),
        "languages": [],
        "links": [],
        "preferences": None,
        "headline": False,
        "day": 3,
        "matches": [],
        "saved": ["junior-developer"],
    },
}

# state: draft (content prepared, awaiting the candidate), approved, or
# withdrawn. ``edited``: the candidate changed the letter before approving.
# Tracking: (stage, day, note, day the follow-up is due or None).
APPLICATIONS = [
    {
        "candidate": "amara",
        "job": "integration-engineer",
        "day": 27,
        "state": "approved",
        "letter": (
            "Your visit-planning app only helps nurses if the data behind it is right, and that is the kind of work "
            "I like most. At Larkspur Payments I wrote Python integrations for six banking partners, where a missed "
            "record mattered.\n\nI have not yet worked with HL7 FHIR and would want to learn it quickly. I would "
            "bring careful testing and clear documentation from the first week."
        ),
        "tracking": [
            ("submitted", 26, "Applied through the Meadowgate careers page.", None),
            ("note", 23, "Under review: the recruiter confirmed they have received it.", None),
            ("interview", 15, "Video interview with two engineers. Good talk about error handling.", None),
            ("rejected", 9, "They chose someone with HL7 FHIR experience. Kind, useful feedback.", None),
        ],
    },
    {
        "candidate": "amara",
        "job": "senior-backend",
        "day": 25,
        "state": "approved",
        "edited": True,
        "letter": (
            "I have spent five years building tracking services at Tidewell Parcels, so a platform that helps small "
            "ports run on time caught my attention. I led the redesign of an API that now serves three million "
            "requests a day, and cut our slowest database queries to a fraction of their old time.\n\nI also enjoy "
            "the mentoring side of senior work. Three junior engineers have grown into confident colleagues on my "
            "team, and I would like to keep doing that at Harbourline."
        ),
        "tracking": [
            ("submitted", 24, "Applied by email to the hiring team.", None),
            ("note", 17, "Shortlisted: one of four people going forward to technical interviews.", None),
            ("interview", 4, "Technical interview passed. The final interview is being arranged.", None),
            ("note", 2, "Send Idris my availability for the final interview.", 0),
        ],
    },
    {
        "candidate": "amara",
        "job": "ecommerce-backend",
        "day": 19,
        "state": "approved",
        "letter": (
            "Delivery slots and stock levels are close to what I do every day at Tidewell Parcels. I have built "
            "Django services that had to balance every night, and used Redis and PostgreSQL to keep busy systems "
            "quick.\n\nI would enjoy making sure the spring sale is memorable for the right reasons."
        ),
        "tracking": [
            ("submitted", 18, "Applied on the Copperfinch website.", None),
            ("note", 12, "Under review: they expect to reply within three weeks.", -5),
        ],
    },
    {
        "candidate": "amara",
        "job": "platform-reliability",
        "day": 9,
        "state": "approved",
        "letter": (
            "I packaged twelve services with Docker and moved them to AWS at Tidewell Parcels, so I know how a "
            "migration like yours looks from the inside. My Kubernetes and Terraform experience is lighter, and I "
            "would rather say so now.\n\nWhat I can promise is steady progress, good notes and alerts that only "
            "ring when they should."
        ),
        "tracking": [
            ("submitted", 8, "Applied by email.", None),
            ("note", 3, "Shortlisted: a first call with Naomi is planned for next week.", None),
        ],
    },
    {
        "candidate": "amara",
        "job": "operations-analyst",
        "day": 16,
        "state": "withdrawn",
        "withdrawn_day": 14,
        "letter": (
            "I write SQL every day and know freight data well from my time at Tidewell Parcels. I would like to "
            "explore whether that experience could be useful to your port managers."
        ),
        "tracking": [],
    },
    {
        "candidate": "tomasz",
        "job": "operations-analyst",
        "day": 25,
        "state": "approved",
        "letter": (
            "At Fernhollow Buses I built the punctuality dashboards that 14 depot managers open every Monday. "
            "Berth turnaround looks like a similar question: where does the time go, and who can change it?\n\n"
            "I would start by sitting with two or three port managers before drawing a single chart."
        ),
        "tracking": [
            ("submitted", 24, "Applied on the Harbourline website.", None),
            ("note", 20, "Shortlisted after a phone call with Naomi.", None),
            ("interview", 13, "Presented a dashboard to the operations team in Bristol.", None),
            ("offer", 2, "Offer received. Reply needed within a week.", -4),
        ],
    },
    {
        "candidate": "tomasz",
        "job": "health-analyst",
        "day": 21,
        "state": "approved",
        "letter": (
            "Reports are only useful if people trust the numbers. At Fernhollow Buses I introduced data quality "
            "checks that halved our reporting errors, and I would like to bring the same care to waiting-time data.\n\n"
            "I studied statistics and work daily in SQL, Python and Power BI."
        ),
        "tracking": [
            ("submitted", 20, "Applied through the Meadowgate careers page.", None),
            ("note", 10, "Under review: interviews are expected in the new year.", None),
        ],
    },
    {
        "candidate": "tomasz",
        "job": "crm-specialist",
        "day": 1,
        "state": "draft",
        "letter": (
            "I have measured online shop experiments and prepared weekly sales reports for 25 shops, so I know how "
            "customer data and real orders fit together. I would like to help Copperfinch decide which emails are "
            "worth sending."
        ),
        "tracking": [],
    },
    {
        "candidate": "priya",
        "job": "product-designer",
        "day": 22,
        "state": "approved",
        "edited": True,
        "letter": (
            "Buying a garden table online should be easier than choosing where to put it. At Osterly Interiors I "
            "designed a room-planning tool and tested it with 40 customers, so furniture shopping is familiar "
            "ground.\n\nAt Bramblegate Digital I now look after a design system used by four teams and review our "
            "work with people who use screen readers. I would love to bring both to Copperfinch."
        ),
        "tracking": [
            ("submitted", 21, "Applied with a link to my portfolio.", None),
            ("note", 16, "Shortlisted: asked to prepare a 20-minute portfolio talk.", None),
            ("interview", 5, "Portfolio talk with Leila and the product team went well.", None),
            ("note", 5, "Ask Leila when they expect to decide.", 1),
        ],
    },
    {
        "candidate": "priya",
        "job": "ux-researcher",
        "day": 13,
        "state": "approved",
        "letter": (
            "Why people give up on a large order is a question I would enjoy answering. I have planned user research "
            "and led usability testing for a furniture business, and I am used to presenting findings to people who "
            "were hoping for a different answer."
        ),
        "tracking": [
            ("submitted", 12, "Applied by email.", None),
            ("note", 6, "Under review: the hiring team is reading applications this week.", None),
        ],
    },
    {
        "candidate": "callum",
        "job": "community-nurse",
        "day": 23,
        "state": "approved",
        "letter": (
            "I miss community nursing. At Rowanfield Care Trust I visited 12 patients a day at home, and seeing how "
            "someone really lives made me better at planning their care.\n\nSince then I have worked on a surgical "
            "ward, where wound care and safe discharge are daily work. I would be glad to bring that back into "
            "people's homes."
        ),
        "tracking": [
            ("submitted", 22, "Applied through the Meadowgate careers page.", None),
            ("interview", 8, "Interview in Leeds with Gareth and a senior nurse.", None),
        ],
    },
    {
        "candidate": "callum",
        "job": "clinical-lead",
        "day": 20,
        "state": "approved",
        "letter": (
            "I lead care planning meetings on my ward and train new colleagues, and I am ready to take on more "
            "responsibility. I would welcome the chance to discuss how I could grow into leading a team."
        ),
        "tracking": [
            ("submitted", 19, "Applied through the Meadowgate careers page.", None),
            ("rejected", 11, "They need more years of experience. Encouraged to apply again later.", None),
        ],
    },
    {
        "candidate": "sofia",
        "job": "marketing-manager",
        "day": 18,
        "state": "approved",
        "letter": (
            "At Hazelcourt Outdoors I manage £250,000 of advertising a year and can say what each part of it "
            "returned. Garden and outdoor customers are people I already know well: they plan early, compare "
            "carefully and come back if you treat them fairly.\n\nI would like to use that knowledge on your spring "
            "range."
        ),
        "tracking": [
            ("submitted", 17, "Applied on the Copperfinch website.", None),
            ("note", 9, "Shortlisted: first interview to be arranged with Marcus.", None),
            ("interview", 3, "First interview with Marcus. We talked mostly about budgets.", None),
        ],
    },
    {
        "candidate": "sofia",
        "job": "crm-specialist",
        "day": 7,
        "state": "approved",
        "letter": (
            "I rebuilt email marketing at Hazelcourt Outdoors around what customers had actually bought, and orders "
            "per email doubled. I would enjoy doing that kind of careful work at Copperfinch."
        ),
        "tracking": [],
    },
]

STAR = [
    "Situation: set the scene briefly",
    "Task: say what you were responsible for",
    "Action: explain what you did",
    "Result: give the outcome and what you learned",
]

# Questions: (category, question, why it is asked, answer steps, words that
# find the CV evidence, practice answer or None, practice status).
INTERVIEWS = [
    {
        "candidate": "amara",
        "job": "senior-backend",
        "day": 16,
        "notes": (
            "Strengths to lead with: API design, PostgreSQL tuning, mentoring.\n"
            "Gap: Kubernetes is preferred and is not on my CV. Say so, then explain the Docker and AWS move.\n"
            "To do: practise drawing the tracking system in ten minutes."
        ),
        "questions": [
            (
                "technical",
                "How would you find and fix a slow PostgreSQL query in a busy booking system?",
                "The job asks you to improve the speed and reliability of PostgreSQL databases.",
                ["How you find the query", "What you read in the query plan", "The change you make", "How you prove it worked"],
                ["PostgreSQL queries"],
                "I start with the statistics view to find which queries cost the most in total, not just the slowest one. "
                "At Tidewell the tracking lookup took 900 ms because it scanned a large table. The query plan showed an "
                "unused index, so I designed one that matched the filter and the sort. It dropped to 60 ms, and I "
                "watched it for a week before closing the work.",
                "ready",
            ),
            (
                "system_design",
                "Design a berth booking service that never lets two ships reserve the same berth.",
                "The team builds REST APIs for berth booking.",
                ["Clarify the rules", "Data model", "How the database prevents double booking", "What the user sees on a conflict"],
                ["parcel tracking API"],
                "I would let the database decide. Each booking has a berth and a time range, with a constraint that "
                "refuses overlapping ranges. The API returns a clear conflict message and offers the next free time.",
                "practising",
            ),
            (
                "coding",
                "Write a function that merges overlapping time ranges.",
                "Booking systems compare time ranges constantly, and Python is a required skill.",
                ["Ask about edge cases", "Sort by start time", "Merge in one pass", "State the cost and test it"],
                ["Python"],
                None,
                "not_started",
            ),
            (
                "role_specific",
                "What makes a REST API pleasant for other teams to use?",
                "REST APIs are a required skill.",
                ["Consistent names", "Useful errors", "Safe changes over time", "An example from your work"],
                ["REST APIs for six"],
                "Predictable names, errors that say what to do next, and never breaking a field someone relies on. With six "
                "banking partners at Larkspur I added new fields and gave notice before removing old ones.",
                "ready",
            ),
            (
                "behavioural",
                "Tell us about someone you helped become a better engineer.",
                "The job includes mentoring two mid-level engineers.",
                STAR,
                ["Mentored three"],
                "One of our junior engineers was nervous about reviews. We paired on small changes for a month, then I asked "
                "them to review my code first. By the end of the year they were leading releases.",
                "ready",
            ),
            (
                "technical",
                "How would you move a Docker service to Kubernetes without downtime?",
                "Docker is required and Kubernetes is preferred.",
                ["What you have done", "What you have not done yet", "Health checks and gradual rollout", "How you would roll back"],
                ["Packaged 12 services"],
                None,
                "practising",
            ),
        ],
    },
    {
        "candidate": "amara",
        "job": "platform-reliability",
        "day": 3,
        "notes": (
            "Gap: Terraform and Kubernetes are both required and neither is on my CV.\n"
            "Plan: finish the small practice cluster before the call and be ready to explain what went wrong with it."
        ),
        "questions": [
            (
                "technical",
                "What should an alert contain to be useful at three in the morning?",
                "The job asks for dashboards and alerts that engineers trust.",
                ["What the user is experiencing", "What to check first", "When not to alert"],
                ["AWS"],
                "It should say what customers cannot do, since when, and the first thing to check. If nobody needs to act, "
                "it belongs on a dashboard instead.",
                "practising",
            ),
            (
                "technical",
                "How do you keep secrets out of Terraform files?",
                "Terraform is a required skill.",
                ["Where secrets live", "How services read them", "How you would spot a mistake"],
                [],
                None,
                "not_started",
            ),
            (
                "system_design",
                "Plan the move of eight services to Kubernetes over six months.",
                "This is the main goal of the contract.",
                ["Choose the first service", "Prepare monitoring", "Move in stages", "Know when you are finished"],
                ["Packaged 12 services"],
                None,
                "practising",
            ),
            (
                "behavioural",
                "Describe a time you had to learn a tool quickly.",
                "The contract is short, so learning speed matters.",
                STAR,
                ["Django services"],
                None,
                "not_started",
            ),
            (
                "role_specific",
                "How would you leave the team able to run everything without you?",
                "This is a six-month contract.",
                ["Shared decisions", "Short written guides", "Practice incidents"],
                ["Mentored three"],
                None,
                "not_started",
            ),
        ],
    },
    {
        "candidate": "tomasz",
        "job": "operations-analyst",
        "day": 17,
        "notes": (
            "Strengths: Power BI, SQL models, working with depot managers.\n"
            "Gap: dbt is preferred. I have built SQL models by hand and can explain how dbt would help."
        ),
        "questions": [
            (
                "technical",
                "Which measures would you show a port manager on one dashboard page, and why?",
                "The job asks for dashboards on berth use and turnaround times.",
                ["Ask what they decide each day", "Choose three measures", "Explain what you leave out"],
                ["punctuality used by"],
                "I would ask what they decide each morning. Then I would show average turnaround, berths in use and the "
                "three longest waits, each compared with last week. Everything else goes on a second page.",
                "ready",
            ),
            (
                "technical",
                "Explain the difference between an inner join and a left join, with an example from operations.",
                "SQL is a required skill.",
                ["Define both", "Give one example", "Mention missing rows"],
                ["Wrote SQL models"],
                "An inner join keeps only ships that have a berth record. A left join keeps every ship and shows a gap where "
                "the berth is missing, which is exactly the problem a manager wants to see.",
                "ready",
            ),
            (
                "behavioural",
                "Tell us about a time your data was wrong.",
                "Managers will act on these reports.",
                STAR,
                ["data quality checks"],
                "A depot appeared to be 100% on time because its late trips were not being recorded. I told the manager the "
                "same day, corrected the report and added a daily check for missing trips.",
                "ready",
            ),
            (
                "role_specific",
                "How would you present a finding a manager does not want to hear?",
                "The job includes presenting monthly findings.",
                ["Speak to them first", "Show the evidence", "Offer a next step"],
                ["14 depot managers"],
                "Privately first, with the numbers and one suggestion, so the meeting is about what to do next.",
                "ready",
            ),
            (
                "coding",
                "Write a query that returns each berth's three longest delays.",
                "This checks everyday SQL skills.",
                ["Rank rows within each berth", "Filter to three", "Handle ties"],
                ["SQL"],
                None,
                "practising",
            ),
        ],
    },
    {
        "candidate": "priya",
        "job": "product-designer",
        "day": 11,
        "notes": (
            "Tell two stories only: the housing application and the room planner.\n"
            "Gap: stakeholder management is required and my CV does not name it. Use the council project as the example.\n"
            "Prepare a question about how design and shops work together."
        ),
        "questions": [
            (
                "role_specific",
                "Walk us through a design that changed because of research.",
                "User research is a required skill.",
                ["The problem", "What you expected", "What people did", "What you changed"],
                ["usability testing with 40"],
                "We thought customers wanted a more realistic room planner. In testing they wanted to know if the sofa would "
                "fit through the door. We added door and stair sizes, and support calls about returns fell.",
                "ready",
            ),
            (
                "technical",
                "How do you check that a checkout page works for someone using a screen reader?",
                "Accessibility is a required skill.",
                ["Structure and labels", "Keyboard use", "Testing with real users"],
                ["accessibility reviews"],
                "I check headings and labels first, then complete the page using only a keyboard, then watch someone who uses "
                "a screen reader every day. The last step always finds something.",
                "ready",
            ),
            (
                "technical",
                "When should a team add something new to a design system?",
                "The role looks after the design system.",
                ["Look for repeated needs", "Agree a small first version", "Write down how to use it"],
                ["Created design systems"],
                None,
                "practising",
            ),
            (
                "behavioural",
                "Tell us about a disagreement with a developer.",
                "The role works closely with two front-end developers.",
                STAR,
                [],
                None,
                "not_started",
            ),
            (
                "system_design",
                "Sketch a better way to choose a delivery slot on a phone.",
                "The job covers the journey through to delivery.",
                ["Who the customer is", "The simplest version", "What could go wrong", "How you would test it"],
                ["prototyping for"],
                None,
                "practising",
            ),
        ],
    },
    {
        "candidate": "callum",
        "job": "community-nurse",
        "day": 12,
        "notes": (
            "Strengths: wound care, records, discharge planning, a year in the community.\n"
            "Gaps: lone working is required and palliative care is preferred; my CV shows neither clearly.\n"
            "To do: describe working alone on home visits, and mention the course I would like to take."
        ),
        "questions": [
            (
                "technical",
                "How do you assess a wound that is not healing as expected at home?",
                "Wound care is a required skill.",
                ["What you look for", "What you record", "Who you involve", "When you visit again"],
                ["Provide wound care"],
                "I compare it with the last measurement and photograph, check for infection and ask about pain, food and "
                "movement. I record what I find, update the plan and speak to the GP or specialist nurse the same day if "
                "I am concerned.",
                "ready",
            ),
            (
                "behavioural",
                "Tell us about a time you raised a safeguarding concern.",
                "Community nurses often work alone in people's homes.",
                STAR,
                ["Raised safeguarding"],
                "A patient seemed anxious whenever a relative was in the room. I found a quiet moment to talk, recorded their "
                "own words, and told the safeguarding lead that day. The patient got the support they needed.",
                "ready",
            ),
            (
                "role_specific",
                "You are running 40 minutes late with four visits left. What do you do?",
                "The job involves managing a caseload across north Leeds.",
                ["Put patients in order of need", "Tell people early", "Ask for help", "Record what changed"],
                ["Visited 12 patients"],
                None,
                "practising",
            ),
            (
                "technical",
                "Which checks do you make before giving medication in a patient's home?",
                "Safe medication is a main duty of the role.",
                ["Right patient, medicine, dose, route and time", "Allergies", "Consent", "Record it"],
                ["medication administration"],
                None,
                "practising",
            ),
            (
                "behavioural",
                "How do you look after yourself after a difficult visit?",
                "Working alone in the community can be demanding.",
                ["What you notice", "Who you talk to", "What helps you return"],
                [],
                None,
                "not_started",
            ),
        ],
    },
    {
        "candidate": "sofia",
        "job": "marketing-manager",
        "day": 5,
        "notes": (
            "Gap: team leadership is required and my CV does not show it. Prepare the example of guiding two freelancers.\n"
            "Bring: one page showing what each £1,000 of advertising returned."
        ),
        "questions": [
            (
                "role_specific",
                "How would you divide a £400,000 budget across a year of garden products?",
                "The job manages a yearly budget of £400,000.",
                ["What you know about the season", "A first split", "What you hold back", "When you would change it"],
                ["Ran Google Ads"],
                "Around half before and during spring, because that is when people decide. I would hold back a tenth for "
                "weather and surprises, and review the rest every month against orders, not clicks.",
                "ready",
            ),
            (
                "technical",
                "Visits from search fell by 20% last month. What do you check first?",
                "SEO and Google Analytics are required skills.",
                ["Is the drop real", "Which pages", "What changed on the site", "What changed outside it"],
                ["Raised visits"],
                None,
                "practising",
            ),
            (
                "behavioural",
                "Tell us about a time you led other people to deliver something.",
                "The job leads a team of three.",
                STAR,
                [],
                None,
                "practising",
            ),
            (
                "technical",
                "How do you decide whether a campaign was worth its cost?",
                "The job reports on the return from its budget.",
                ["The question you agreed at the start", "What you compare with", "What you cannot know"],
                ["Reported on campaigns"],
                None,
                "not_started",
            ),
            (
                "behavioural",
                "Describe a campaign that did not work.",
                "The team wants to see how you learn.",
                STAR,
                [],
                None,
                "not_started",
            ),
        ],
    },
]  # fmt: skip

# (organisation, requested by, candidate, day asked, outcome, day decided, day withdrawn)
SHARING = [
    ("harbourline", "idris", "amara", 23, "granted", 22, None),
    ("harbourline", "naomi", "tomasz", 19, "granted", 19, None),
    ("harbourline", "naomi", "priya", 15, "rejected", 14, None),
    ("harbourline", "idris", "jonah", 1, "pending", None, None),
    ("meadowgate", "gareth", "callum", 21, "granted", 20, None),
    ("meadowgate", "gareth", "tomasz", 16, "granted", 14, None),
    ("meadowgate", "rosalind", "amara", 24, "revoked", 23, 9),
    ("copperfinch", "leila", "priya", 20, "granted", 19, None),
    ("copperfinch", "marcus", "sofia", 12, "granted", 11, None),
    ("copperfinch", "leila", "amara", 5, "pending", None, None),
]
