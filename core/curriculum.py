"""Four-year computing curriculum, transcribed from the supplied guide, pp. 47–69.

Placement comes from the table, not the numeric course prefix. CS227 is printed
as a project prerequisite although the shared project is listed as CSC227.
GENXXX is an unnamed university elective slot. It has no bookable course code.
"""

MAJORS = {"AI": "الذكاء الاصطناعي", "BIO": "المعلوماتية الحيوية", "SEC": "الأمن السيبراني"}
DEGREE_CREDITS = 138

# code: (title, credits, prerequisite codes)
COURSES = {
    "NUNI301": ("مهارات جامعية (مقرر تجريبي محلي)", 2, ""),
    "GEN002": ("English (1)", 2, ""),
    "BAS112": ("Calculus", 3, ""),
    "BAS113": ("Linear Algebra", 3, ""),
    "BAS114": ("Physics", 3, ""),
    "GEN001": ("Information Technology", 2, ""),
    "CSC115": ("Introduction to Computer Systems", 2, ""),
    "BAS116": ("Basic Electricity & Electronics", 3, ""),
    "GEN101": ("English (2)", 2, "GEN002"),
    "BAS123": ("Probability and Statistics", 3, "BAS113"),
    "CSC124": ("Structural Programming", 3, "CSC115"),
    "CSC125": ("Database Management Systems", 3, ""),
    "BAS126": ("Discrete Structures", 3, "BAS113"),
    "AI127": ("Introduction to Artificial Intelligence", 3, ""),
    "CSC222": ("Algorithms and Data Structure", 2, "BAS113"),
    "BAS221": ("Modeling and Simulation", 3, "CSC124"),
    "CSC214": ("Computer Networks and Data Communication", 3, "CSC115"),
    "CSC223": ("Computer Architecture", 3, "CSC115"),
    "AI216": ("Machine Learning and Pattern Recognition", 3, "AI127"),
    "AI215": ("Digital Logic Design", 3, "BAS116"),
    "CSC213": ("Data Mining and Exploration", 3, "CSC222"),
    "AI224": ("Artificial Intelligence Programming Languages", 3, "AI127"),
    "AI225": ("Processing Formal and Natural Languages", 3, "AI216"),
    "CSC227": ("Work-based Professional Project", 6, "CSC124 CSC125"),
    "CSC313": ("Computer Graphics and Vision", 3, "BAS113"),
    "BAS212": ("Operations Research", 2, "BAS123"),
    "CSC322": ("Cloud Architecture and Computing", 3, "CSC223"),
    "GEN211": ("Intellectual Property", 2, ""),
    "AI314": ("Agent Based Systems", 2, "BAS221"),
    "AI315": ("Computational Cognitive Science", 3, "BAS221"),
    "AI324": ("Automated Reasoning", 3, "AI314"),
    "AI325": ("Human Computer Interaction", 3, "AI225"),
    "AI326": ("Embedded Systems and Automation", 3, "AI314"),
    "AI323": ("Computational Neuroscience", 2, "AI216"),
    "CSC311": ("Big Data Analytics", 3, "CSC125 CSC322"),
    "AI411": ("Principles and Design of IoT Systems", 3, "AI326 AI216"),
    "AI412": ("Theory of Automata and Formal Languages", 3, "AI225"),
    "AI413": ("Interactive Systems Design", 3, "AI225"),
    "AI414": ("Cyber-Physical Systems", 3, "AI326 CSC312"),
    "AI415": ("Graduation Project in AI (I)", 3, "CS227"),
    "AI421": ("Data Center Virtualization", 2, "CSC322"),
    "AI422": ("Embedded and Real Time Operating Systems", 3, "AI326"),
    "AI423": ("Wireless Sensor Protocols and Programming", 3, "AI314 AI412"),
    "AI424": ("Deep Learning", 3, "AI216"),
    "AI425": ("Graduation Project in AI (II)", 3, "AI415"),
    "AIE31": ("Fog Computing", 3, "CSC322"),
    "AIE32": ("Virtual Environment", 3, "AI411"),
    "SEC422": ("Cyber Security Risk Management", 3, "SEC411"),
    "AIE431": ("Cloud Storage Infrastructure", 3, "CSC322"),
    "AIE42": ("Software Architecture and Interoperability", 3, "AI411 CSC223"),
    "AIE44": ("Cloud Strategy Planning and Management", 3, "CSC322"),
    "AIE45": ("New Trends in IoT", 3, "CSC322"),
    "AIE46": ("New Trends in AI", 3, "CSC322"),
    "BIO314": ("Introduction to Bioinformatics", 2, "CSC115"),
    "BIO312": ("Biological Data Base", 3, "CSC125"),
    "BIO315": ("Molecular and Cell Biology", 3, ""),
    "BIO321": ("Basic and Population Genetics", 2, "BIO315"),
    "BIO322": ("Biochemistry", 3, "BIO312"),
    "BIO325": ("Computational Biology", 3, "BIO315"),
    "BIO411": ("Genetic Engineering", 3, "BIO321"),
    "BIO413": ("Biological Sequence Analysis", 3, "BIO315"),
    "BIO414": ("Genomics and Protomics", 3, "BIO315"),
    "BIO324": ("Bioinformatics Programming", 3, "CSC124"),
    "BIO415": ("Graduation Project in Bioinformatics (I)", 3, "CS227"),
    "BIO421": ("Basic Modeling in Biotechnology", 3, "AI215 BIO411"),
    "BIO423": ("Biometrics", 3, "BIO315"),
    "BIO422": ("Computational Gene Finding and Genome Assembly", 3, "BIO414"),
    "BIO425": ("Graduation Project in Bioinformatics (II)", 3, "BIO415"),
    "CSC312": ("Computer Security and Cryptography", 3, "CSC214 GEN211"),
    "BIOE31": ("Methods and Applications of Molecular Modeling", 3, "BIO411"),
    "BIOE42": ("Multicellular Life", 3, "BIO414"),
    "BIOE44": ("Recombinant DNA Techniques", 3, "BIO414"),
    "BIOE46": ("New Trends in Bio-Informatics", 3, "BIO414"),
    "SEC411": ("Foundations of Cyber Security", 3, "CSC312"),
    "SEC412": ("Cyber Incident Response and Computer Network Forensics", 3, "CSC312"),
    "SEC413": ("Network Visualization and Vulnerability Detection", 2, "CSC312"),
    "SEC415": ("Graduation Project in Cyber Security (I)", 3, "CS227"),
    "SEC421": ("Secure Systems Architecture", 3, "SEC411"),
    "SEC423": ("Verification of Formal Reactive Systems", 3, "SEC413"),
    "SEC424": ("Digital Forensics", 3, "SEC412"),
    "SEC425": ("Graduation Project in Cyber Security (II)", 3, "SEC415"),
    "SECE32": ("Ethical Hacking", 3, "SEC412"),
    "SECE43": ("Virtualization and Cloud Security", 3, "CSC322"),
    "SECE44": ("Cyber Criminology", 3, "SEC411"),
    "SECE45": ("Enterprise Security and Information Assurance", 3, "CSC312"),
    "SECE46": ("Systems Administration and Network Services", 3, "CSC214"),
    "SECE47": ("Cyber Intelligence", 3, "SEC412"),
    "SEC48": ("New Trends on Cyber Security", 3, "SEC412"),
}

# Each row is one regular semester. UNI and OPTION describe slots, not courses.
PLANS = {
    "COMMON": [
        "GEN002 BAS112 BAS113 BAS114 GEN001 CSC115 BAS116",
        "GEN101 BAS123 CSC124 CSC125 BAS126 AI127",
        "CSC222 BAS221 CSC214 CSC223 AI216 AI215",
        "CSC213 UNI AI224 AI225 CSC227",
    ],
    "AI": [
        "CSC313 BAS212 CSC322 GEN211 AI314 AI315 OPTION",
        "UNI AI324 AI325 AI326 AI323 CSC311",
        "AI411 AI412 AI413 AI414 AI415 OPTION",
        "AI421 AI422 AI423 AI424 AI425 OPTION",
    ],
    "BIO": [
        "CSC322 BAS212 BIO314 GEN211 BIO312 BIO315 UNI",
        "BIO321 AI323 BIO322 CSC311 BIO325 OPTION",
        "BIO411 BIO413 BIO414 BIO324 BIO415 OPTION",
        "BIO421 BIO423 BIO422 AI424 BIO425 OPTION",
    ],
    "SEC": [
        "CSC312 BAS212 CSC322 GEN211 AI314 AI315 NUNI301",
        "CSC311 AI323 AI324 AI325 AI326 OPTION",
        "SEC411 SEC412 SEC413 AI414 SEC415 OPTION",
        "SEC421 SEC422 SEC423 SEC424 SEC425 OPTION",
    ],
}
OPTIONS = {
    "AI": "AIE31 AIE32 SEC422 AIE431 AIE42 AIE44 AIE45 AIE46",
    "BIO": "CSC312 AI315 BIOE31 BIOE42 BIOE44 BIOE46",
    "SEC": "AIE31 SECE32 SECE43 SECE44 SECE45 SECE46 SECE47 SEC48",
}


def semester(year: int, term: int, major: str = "") -> dict:
    if type(year) is not int or type(term) is not int or year not in (1, 2, 3, 4) or term not in (1, 2):
        raise ValueError("اختر سنة من 1 إلى 4 وترم 1 أو 2.")
    if year > 2 and (not isinstance(major, str) or major.upper() not in MAJORS):
        raise ValueError("من سنة تالتة اختار قسم AI أو BIO أو SEC.")
    track = "COMMON" if year <= 2 else major.upper()
    index = ((year - 1) % 2) * 2 + term - 1
    rows = PLANS[track][index].split()
    required = [code for code in rows if code in COURSES]
    options = OPTIONS[track].split() if "OPTION" in rows else []
    university_slot = "UNI" in rows
    credits = sum(COURSES[code][1] for code in required) + 3 * bool(options) + 2 * university_slot
    return {"year": year, "term": term, "track": track, "required": required, "options": options,
            "university_elective": university_slot, "credits": credits}
