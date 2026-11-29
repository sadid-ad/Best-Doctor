"""Parse only displayed professional information from a public WordPress profile."""

import re
from datetime import datetime
from urllib.parse import urlparse

from bs4 import BeautifulSoup


def visible(node):
    return node.get_text(" ", strip=True) if node else ""


def parse_schedule(label):
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    match = re.search(
        r"([A-Za-z]{3}(?:,\s*[A-Za-z]{3})*):\s*(\d{1,2}:\d{2}\s*[AP]M)\s*[–—-]\s*(\d{1,2}:\d{2}\s*[AP]M)",
        label,
    )
    if not match:
        return []
    try:
        weekdays = [days.index(day.strip()) for day in match[1].split(",")]
        start, end = [
            datetime.strptime(time.replace(" ", ""), "%I:%M%p").strftime("%H:%M")
            for time in match.groups()[1:]
        ]
    except ValueError:
        return []
    return [
        {"weekday": day, "opens": start, "closes": end}
        for day in weekdays
        if start != end
    ]


def extract_profile(html):
    soup = BeautifulSoup(html, "html.parser")
    main = soup.select_one(".profile-main")
    if main is None:
        raise ValueError("Doctor profile markup is missing")
    info = {}
    for row in soup.select(".info-table tr"):
        cells = row.select("td")
        if len(cells) == 2:
            info[visible(cells[0])] = visible(cells[1])
    facts = {
        visible(node.find("p")): visible(node.find("b"))
        for node in soup.select(".quick-facts > div")
    }
    fields = {"degrees": visible(main.select_one(".profile-cred"))}
    for label, key in [
        ("Gender", "gender"),
        ("Languages", "languages"),
        ("Designation", "designation"),
    ]:
        if info.get(label):
            fields[key] = info[label]
    experience = re.fullmatch(r"(\d+)\s+years?", facts.get("Experience", ""), re.I)
    if experience:
        fields["experience"] = int(experience[1])
    fee = re.fullmatch(r"৳\s*([\d,]+)", facts.get("Consultation Fee", ""))
    if fee:
        fields["min_fee"] = int(fee[1].replace(",", ""))
    types = [item.strip() for item in facts.get("Consultation Type", "").split(",")]
    fields["consultation_types"] = [
        item
        for item in types
        if item in ("In-Clinic Visit", "Telehealth", "Online Video")
    ]
    website = main.select_one(".profile-locations a[href]")
    if website and urlparse(website["href"]).scheme in ("https", "http"):
        fields["website"] = website["href"]
    for heading in soup.select(".panel h3"):
        if visible(heading) == "Services Provided":
            fields["services"] = "\n".join(
                visible(li) for li in heading.parent.select("li")
            )
    chambers = []
    for card in soup.select(".chamber-card"):
        rows = [visible(span) for span in card.select(".chamber-meta span")]
        meta = " ".join(rows)
        amount = re.search(r"Fee:\s*([\d,]+)", meta)
        phone = card.select_one('a[href^="tel:"]')
        chambers.append(
            {
                "name": visible(card.select_one(".chamber-name")),
                "address": visible(card.select_one(".chamber-addr")),
                "fee": int(amount[1].replace(",", "")) if amount else None,
                "phone": phone["href"][4:] if phone else "",
                "source_schedule": rows[0] if rows else "",
                "schedules": parse_schedule(meta),
            }
        )
    return {"fields": fields, "chambers": chambers}
