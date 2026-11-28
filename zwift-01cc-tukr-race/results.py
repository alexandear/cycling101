# /// script
# requires-python = ">=3.12"
# dependencies = ["cryptography"]
# ///
"""Build a styled HTML results page from a Zwift event page saved as .mhtml.

Usage:
    uv run results.py EXPORT.mhtml [-o OUTPUT.html] [--clubs clubs.csv]

Each rider's gender, avatar, age, weight, height, racing score, level, lifetime distance,
FTP, power source and platform come from their Zwift athlete profile. The
Zwift API token is taken from the zwift.com login in Chrome, so sign in there
first (see README.md); no password or stored token is needed.

clubs.csv (read by default when present) has two columns, name and club, and
overrides the club parsed from the rider name, e.g.:
    Igor Ivchenko,BFCC
"""

import argparse
import csv
import email
import email.utils
import html
import json
import re
import urllib.request
from html.parser import HTMLParser
from datetime import datetime
from pathlib import Path

import zwift_token

DEFAULT_EVENT_URL = "https://01cycling.club/en/events/evt_01m84x2m6eha4e4jhxfgcaq77m"
DEFAULT_ZWIFT_URL = "https://www.zwift.com/eu/events/view/5814633"
DEFAULT_YOUTUBE_URL = "https://www.youtube.com/live/-q2d1JOFJ0Y"
PROFILE_URL = "https://us-or-rly101.zwift.com/api/profiles/{}"
ATHLETE_URL = "https://www.zwift.com/athlete/{}/racing"

# Athlete page link: "https://www.zwift.com/athlete/6840580/racing"
ATHLETE_RE = re.compile(r"/athlete/(\d+)")

# Emoji, including flags and joiners: "Maks 🇺🇦 Tym", "Oleksii Shapoval 🦎"
EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+")

# Full club names for the tags riders put in their Zwift names.
CLUB_NAMES = {
    "VeloGO": "VeloGO KCT",
    "TUKR": "Team Ukraine",
    "FAST LANE": "Fast Lane",
}

CLUB_PATTERNS = [
    # Round or square brackets: "Oleh Domanchuk (BFCC)", "Vitalii L. [TUKR]"
    re.compile(r"\s*[(\[]\s*([\w-]+)\s*[)\]]"),
    # Between pipes: "Misha Boyko | FAST LANE |"
    re.compile(r"\s*\|\s*([^|]+?)\s*\|"),
    # Known club suffix without delimiters: "Alex Morozov VeloGO_KCT"
    re.compile(r"\s+(VeloGO)\w*", re.I),
]


def split_club(raw_name):
    """'Oleh Domanchuk (BFCC)' -> ('Oleh Domanchuk', 'BFCC')"""
    for pattern in CLUB_PATTERNS:
        match = pattern.search(raw_name)
        if match:
            return " ".join(pattern.sub(" ", raw_name).split()), match.group(1)
    return " ".join(raw_name.split()), ""


class ResultsParser(HTMLParser):
    """Collects text of every table cell, row by row."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.athletes = []
        self.row = None
        self.athlete = ""
        self.cell = None
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        elif tag == "tr":
            self.row = []
            self.athlete = ""
        elif tag == "a" and self.row is not None:
            match = ATHLETE_RE.search(dict(attrs).get("href") or "")
            if match:
                self.athlete = match[1]
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.athletes.append(self.athlete)
            self.row = None

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.cell is not None and data.strip():
            self.cell.append(data.strip())


def read_mhtml(path):
    msg = email.message_from_binary_file(open(path, "rb"))
    part = next(p for p in msg.walk() if p.get_content_type() == "text/html")
    # Chrome omits the charset, so the payload must be decoded explicitly.
    return part.get_payload(decode=True).decode("utf-8"), email.utils.parsedate_to_datetime(msg["Date"])


def parse_gap(gap):
    """'+2:09.52' -> 129.52, '+0.60' -> 0.6"""
    seconds = 0.0
    for chunk in gap.lstrip("+").split(":"):
        seconds = seconds * 60 + float(chunk)
    return seconds


def format_gap(seconds):
    minutes, secs = divmod(round(seconds, 2), 60)
    if minutes:
        return f"+{int(minutes)}:{secs:05.2f}"
    return f"+{secs:.2f}"


def normalize(name):
    return " ".join(name.split()).casefold()


def parse_riders(page):
    parser = ResultsParser()
    parser.feed(page)
    riders = []
    for row, athlete in zip(parser.rows, parser.athletes):
        # Data rows: rank, avatar, [name, hr], [time, gap], [watts, wkg], ...
        if len(row) < 5 or not row[0] or not row[0][0].isdigit():
            continue
        raw_name, hr = row[2][0], row[2][1]
        name, club = split_club(EMOJI_RE.sub(" ", raw_name))
        club = CLUB_NAMES.get(club, club)
        if name.isupper():
            name = name.title()  # "SERHIY SHEYGETS" -> "Serhiy Sheygets"
        # Peak power cells after the average: [watts, wkg] for 20 min, 5 min and 15 sec.
        peaks = [cell if len(cell) == 2 else ["", ""] for cell in row[5:8]]
        peaks += [["", ""]] * (3 - len(peaks))
        riders.append({
            "athlete": athlete,
            "name": name,
            "club": club,
            "time": row[3][0],
            "gap": parse_gap(row[3][1]),
            "watts": row[4][0],
            "wkg": row[4][1],
            "p20": peaks[0],
            "p5": peaks[1],
            "p15": peaks[2],
            "hr": hr.removesuffix("bpm"),
        })
    title = parser.title.split(" - ")[0].strip()
    return title, riders


def parse_meta(page, saved):
    """Tagline, start date and course from the event page; the year comes from when the page was saved."""
    text = re.sub(r"<[^>]+>", "\n", re.sub(r"<(script|style|svg).*?</\1>", "", page, flags=re.S))
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    # "IN THE NAME OF HOLY WATT ©"
    tagline = re.search(r"^([^\n]+?\s*©)$", text, re.M)
    # "Saturday, November 28\n10:30 AM GMT+2"
    date = re.search(r"^(\w+day, \w+ \d+)\n(\d+:\d+ [AP]M)", text, re.M)
    # "Pacific Pursuit\n1\n5\n1\nLap\n54.1\nkm\n381\nm"
    course = re.search(r"^([^\n]+)\n(?:\d+\n){3}(\d*)\s*Laps?\n([\d.]+)\nkm\n([\d.]+)\nm$", text, re.M)
    start = datetime.strptime(f"{date[1]} {saved.year} {date[2]}", "%A, %B %d %Y %I:%M %p") if date else saved
    details, details_uk = [], []
    if course:
        details = [course[1], f"{course[3]} km", f"{course[4]} m"]
        details_uk = [course[1], f"{course[3]} км", f"{course[4]} м"]
    return {
        "tagline": tagline[1] if tagline else "",
        "day": f"{start:%d.%m.%Y}",
        "weekday": f"{start:%a}".upper(),
        "weekday_uk": UK_WEEKDAYS[start.weekday()],
        "details_uk": " · ".join(details_uk),
        "time": f"{start:%H:%M}",
        "details": " · ".join(details),
        "year": str(start.year),
    }


def fetch_profile(athlete, token):
    req = urllib.request.Request(PROFILE_URL.format(athlete), headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def racing_score(profile):
    """Score shown on the athlete's racing page, e.g. 850; empty when the athlete has none."""
    score = (profile.get("competitionMetrics") or {}).get("racingScore")
    return str(round(score)) if score else ""


def rider_age(profile):
    """Age from the athlete's profile, e.g. 43; empty when the athlete hides it."""
    age = profile.get("age")
    return str(age) if age else ""


def rider_weight(profile):
    """Weight in kg from the profile's grams, e.g. 72500 -> '72.5'; empty when unknown."""
    grams = profile.get("weight")
    return f"{grams / 1000:g}" if grams else ""


def rider_height(profile):
    """Height in cm from the profile's millimeters, e.g. 1800 -> '180'; empty when unknown."""
    mm = profile.get("height")
    return str(round(mm / 10)) if mm else ""


def avatar(profile):
    """Profile image URL, e.g. 'https://static-cdn.zwift.com/prod/profile/e8cb056d-3118287'; empty when unset."""
    return profile.get("imageSrc") or ""


def level(profile):
    """Zwift level from the achievement level in hundredths, e.g. 4274 -> '42'; empty when unknown."""
    achievement = profile.get("achievementLevel")
    return str(achievement // 100) if achievement else ""


def total_distance(profile):
    """Lifetime distance in km from the profile's meters, e.g. 3547250 -> '3547'; empty when unknown."""
    meters = profile.get("totalDistance")
    return str(round(meters / 1000)) if meters else ""


def ftp(profile):
    """FTP in watts set in the profile, e.g. 219; empty when unknown."""
    watts = profile.get("ftp")
    return str(watts) if watts else ""


def ftp_wkg(profile):
    """FTP per kg from the profile's watts and grams, e.g. 219 W and 72500 g -> '3.02'; empty when unknown."""
    watts, grams = profile.get("ftp"), profile.get("weight")
    return f"{watts / grams * 1000:.2f}" if watts and grams else ""


def power_source(profile):
    """Power source model from the profile, e.g. 'Smart Trainer'; empty when unknown."""
    return profile.get("powerSourceModel") or ""


# OS in the game client's user agent: "CNL/3.84.0 (Windows 10; Windows 10.0.26300) zwift/1.0.169052 game/1.126.0"
USER_AGENT_OS_RE = re.compile(r"\(([^)]+)\)")

# Platform by the OS name the user agent starts with; plain "Darwin Kernel" is macOS.
PLATFORMS = {"Windows": "Windows", "macOS": "macOS", "Darwin": "macOS", "iOS": "iOS", "tvOS": "Apple TV", "Android": "Android"}


def platform(profile):
    """Platform running Zwift from the user agent, e.g. '... (tvOS 27.2.1) ...' -> 'Apple TV'; empty when unknown."""
    match = USER_AGENT_OS_RE.search(profile.get("userAgent") or "")
    if not match:
        return ""
    os_name = match[1].split()[0]
    return PLATFORMS.get(os_name, os_name)


# Ukrainian names of power source models.
POWER_SOURCES_UK = {
    "Smart Trainer": "Смарт-тренажер",
    "Power Meter": "Вимірювач потужності",
}


def load_clubs(path):
    with open(path, newline="", encoding="utf-8") as f:
        return {normalize(name): club.strip() for name, club in csv.reader(f) if name}


CSV_FIELDS = [
    "gender", "place", "name", "age", "weight", "height", "score", "club", "athlete", "profile", "time", "gap", "hr", "watts", "wkg",
    "p20_watts", "p20_wkg", "p5_watts", "p5_wkg", "p15_watts", "p15_wkg", "level", "distance", "ftp", "ftp_wkg", "power_source",
    "platform", "avatar",
]


def write_csv(path, men, women):
    """One row per rider; place and gap are within the rider's gender, as in the HTML tables."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, CSV_FIELDS)
        writer.writeheader()
        for gender, riders in (("M", men), ("F", women)):
            leader_gap = riders[0]["gap"] if riders else 0
            for place, r in enumerate(riders, 1):
                writer.writerow({
                    "gender": gender,
                    "place": place,
                    "name": r["name"],
                    "age": r["age"],
                    "weight": r["weight"],
                    "height": r["height"],
                    "score": r["score"],
                    "club": r["club"],
                    "athlete": r["athlete"],
                    "profile": ATHLETE_URL.format(r["athlete"]),
                    "time": r["time"],
                    "gap": format_gap(r["gap"] - leader_gap),
                    "hr": r["hr"] if r["hr"] != "0" else "",
                    "watts": r["watts"],
                    "wkg": r["wkg"],
                    "p20_watts": r["p20"][0], "p20_wkg": r["p20"][1],
                    "p5_watts": r["p5"][0], "p5_wkg": r["p5"][1],
                    "p15_watts": r["p15"][0], "p15_wkg": r["p15"][1],
                    "level": r["level"],
                    "distance": r["distance"],
                    "ftp": r["ftp"],
                    "ftp_wkg": r["ftp_wkg"],
                    "power_source": r["power_source"],
                    "platform": r["platform"],
                    "avatar": r["avatar"],
                })


def power_cell(key, watts, wkg):
    if not watts:
        return f'<td class="c-{key} num"><span class="unit">–</span></td>'
    return f'<td class="c-{key} num"><b>{watts}</b><small>{wkg}</small></td>'


def render_rows(riders):
    leader_gap = riders[0]["gap"] if riders else 0
    rows = []
    for place, r in enumerate(riders, 1):
        gap = format_gap(r["gap"] - leader_gap)
        data = {
            "place": place,
            "name": r["name"],
            "club": r["club"],
            "score": r["score"] or "0",
            "level": r["level"] or "0",
            "distance": r["distance"] or "0",
            "ftp": r["ftp"] or "0",
            "ftpwkg": r["ftp_wkg"] or "0",
            "time": parse_gap(r["time"]),
            "power": r["watts"],
            "wkg": r["wkg"],
            "source": r["power_source"],
            "platform": r["platform"],
        }
        powers = {"p20": r["p20"], "p5": r["p5"], "p15": r["p15"]}
        data |= {key: watts or "0" for key, (watts, _) in powers.items()}
        data |= {f"{key}wkg": wkg or "0" for key, (_, wkg) in powers.items()}
        attrs = " ".join(f'data-{k}="{html.escape(str(v))}"' for k, v in data.items())
        medal = f' class="p{place}"' if place <= 3 else ""
        score_cell = r["score"] or '<span class="unit">–</span>'
        level_cell = r["level"] or '<span class="unit">–</span>'
        distance_cell = r["distance"] or '<span class="unit">–</span>'
        ftp_cell = r["ftp"] or '<span class="unit">–</span>'
        ftp_wkg_cell = r["ftp_wkg"] or '<span class="unit">–</span>'
        avatar_img = ""
        if r["avatar"]:
            avatar_img = f'<img class="avatar" src="{html.escape(r["avatar"])}" alt="" loading="lazy">'
        source = r["power_source"]
        source_cell = '<span class="unit">–</span>'
        if source in POWER_SOURCES_UK:
            source_cell = f'<span {uk(POWER_SOURCES_UK[source])}>{html.escape(source)}</span>'
        elif source:
            source_cell = html.escape(source)
        platform_cell = html.escape(r["platform"]) or '<span class="unit">–</span>'
        rows.append(
            f"<tr{medal} {attrs}>"
            f'<td class="c-place"><span class="place">{place}</span></td>'
            f'<td class="c-name"><a href="{ATHLETE_URL.format(r["athlete"])}" target="_blank" rel="noopener">'
            f'{avatar_img}{html.escape(r["name"])}</a></td>'
            f'<td class="c-score num">{score_cell}</td>'
            f'<td class="c-level num">{level_cell}</td>'
            f'<td class="c-club"><span class="club">{html.escape(r["club"])}</span></td>'
            f'<td class="c-time num"><b>{r["time"]}</b><small>{gap}</small></td>'
            f'<td class="c-power num"><b>{r["watts"]}</b></td>'
            f'<td class="c-wkg num"><b>{r["wkg"]}</b></td>'
            + "".join(power_cell(key, *value) for key, value in powers.items()) +
            f'<td class="c-distance num">{distance_cell}</td>'
            f'<td class="c-ftp num">{ftp_cell}</td>'
            f'<td class="c-ftp-wkg num">{ftp_wkg_cell}</td>'
            f'<td class="c-source">{source_cell}</td>'
            f'<td class="c-platform">{platform_cell}</td>'
            "</tr>"
        )
    return "\n".join(rows)


PEAK_UNIT = ("W · W/kg", "Вт · Вт/кг")

COLUMNS = [
    # class, (title, Ukrainian title), (unit, Ukrainian unit), sort key, (tooltip, Ukrainian tooltip)
    ("c-place", ("#", "#"), None, "place", None),
    ("c-name", ("Name", "Ім'я"), None, "name", ("Name without club tag or emoji", "Ім'я без клубу та емодзі")),
    ("c-score num", ("Score", "Рейтинг"), None, "score", ("Zwift Racing Score", "Гоночний рейтинг Zwift")),
    ("c-level num", ("Level", "Рівень"), None, "level", ("Zwift level", "Рівень у Zwift")),
    ("c-club", ("Club", "Клуб"), None, "club", ("Club from the rider's name", "Клуб з імені")),
    ("c-time num", ("Time · Gap", "Час · Відставання"), None, "time", None),
    ("c-power num", ("Watts", "Вати"), None, "power", ("Average watts", "Середні вати")),
    ("c-wkg num", ("W/kg", "Вт/кг"), None, "wkg", ("Average W/kg", "Середні Вт/кг")),
    ("c-p20 num", ("20 min", "20 хв"), PEAK_UNIT, "p20", ("Best 20-min watts", "Найкращі вати за 20 хв")),
    ("c-p5 num", ("5 min", "5 хв"), PEAK_UNIT, "p5", ("Best 5-min watts", "Найкращі вати за 5 хв")),
    ("c-p15 num", ("15 sec", "15 с"), PEAK_UNIT, "p15", ("Best 15-sec watts", "Найкращі вати за 15 с")),
    ("c-distance num", ("Distance", "Дистанція"), ("km", "км"), "distance",
     ("Lifetime distance ridden in Zwift", "Загальна дистанція в Zwift")),
    ("c-ftp num", ("FTP", "FTP"), ("W", "Вт"), "ftp", ("FTP from the Zwift profile", "FTP з профілю Zwift")),
    ("c-ftp-wkg num", ("FTP/kg", "FTP/кг"), ("W/kg", "Вт/кг"), "ftpwkg",
     ("FTP divided by weight from the Zwift profile", "FTP, поділене на вагу, з профілю Zwift")),
    ("c-source", ("Power source", "Джерело потужності"), None, "source",
     ("Power source from the Zwift profile", "Джерело потужності з профілю Zwift")),
    ("c-platform", ("Platform", "Платформа"), None, "platform",
     ("Platform running Zwift, from the Zwift profile", "Платформа, на якій запущено Zwift, з профілю Zwift")),
]

UK_WEEKDAYS = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "НД"]


def uk(text):
    """Attribute with the Ukrainian translation, swapped in by the page's language switch."""
    return f'data-uk="{html.escape(text)}"'


def render_head(table_id):
    cells = []
    for cls, (title, title_uk), unit, sort_key, tooltip in COLUMNS:
        label = f'<span {uk(title_uk)}>{html.escape(title)}</span>'
        if unit:
            label += f' <span class="u" {uk(unit[1])}>{html.escape(unit[0])}</span>'
        hint = ""
        if tooltip:
            hint = f' title="{html.escape(tooltip[0])}" data-uk-title="{html.escape(tooltip[1])}"'
        cells.append(
            f'<th class="{cls}" scope="col"><div class="col">'
            f'<button type="button" class="sort" data-sort="{sort_key}"{hint}>{label}</button></div></th>'
        )
    return "<tr>" + "".join(cells) + "</tr>"


def render_tab(caption, caption_uk, riders, selected):
    table_id = caption.lower()
    return (
        f'<button type="button" role="tab" id="{table_id}-tab" aria-controls="{table_id}" aria-selected="{str(selected).lower()}">'
        f'<span {uk(caption_uk)}>{caption}</span><sup class="count">{len(riders)}</sup></button>'
    )


def render_table(caption, riders, selected):
    table_id = caption.lower()
    return f"""
  <section id="{table_id}" role="tabpanel" aria-labelledby="{table_id}-tab"{"" if selected else " hidden"}>
    <div class="scroll">
      <table>
        <thead>{render_head(table_id)}</thead>
        <tbody>
{render_rows(riders)}
        </tbody>
      </table>
    </div>
  </section>"""


def render_tables(men, women):
    """Men and Women tables behind tabs; Men is shown first."""
    return f"""
  <div class="sheets">
    <div class="gender-tabs" role="tablist">{render_tab("Men", "Чоловіки", men, True)}{render_tab("Women", "Жінки", women, False)}</div>{render_table("Men", men, True)}{render_table("Women", women, False)}
  </div>"""


def render_page(title, meta, links, men, women):
    page = (Path(__file__).parent / "template.html").read_text(encoding="utf-8")
    for key, value in {**meta, **links, "title": title}.items():
        page = page.replace("{{" + key + "}}", html.escape(value))
    return "<!doctype html>\n" + page.replace("{{tables}}", render_tables(men, women))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export", help="Zwift event page saved as .mhtml")
    ap.add_argument("-o", "--output", default="Race_results_28112026_01CC_TUKR.html")
    ap.add_argument("--csv", help="CSV with all rider data (default: OUTPUT with .csv extension)")
    ap.add_argument("--event-url", default=DEFAULT_EVENT_URL, help="link to the event page")
    ap.add_argument("--zwift-url", default=DEFAULT_ZWIFT_URL, help="link to the Zwift event page")
    ap.add_argument("--youtube-url", default=DEFAULT_YOUTUBE_URL, help="link to the YouTube live stream")
    ap.add_argument("--clubs", default="clubs.csv", help="CSV with name,club rows that override parsed clubs")
    args = ap.parse_args()

    page, saved = read_mhtml(args.export)
    title, riders = parse_riders(page)
    meta = parse_meta(page, saved)
    if Path(args.clubs).exists():
        clubs = load_clubs(args.clubs)
        for r in riders:
            r["club"] = clubs.get(normalize(r["name"]), r["club"])

    token = zwift_token.access_token()
    men, women = [], []
    for r in riders:
        profile = fetch_profile(r["athlete"], token)
        r["age"] = rider_age(profile)
        r["weight"] = rider_weight(profile)
        r["height"] = rider_height(profile)
        r["score"] = racing_score(profile)
        r["avatar"] = avatar(profile)
        r["level"] = level(profile)
        r["distance"] = total_distance(profile)
        r["ftp"] = ftp(profile)
        r["ftp_wkg"] = ftp_wkg(profile)
        r["power_source"] = power_source(profile)
        r["platform"] = platform(profile)
        (men if profile["male"] else women).append(r)

    links = {"event_url": args.event_url, "zwift_url": args.zwift_url, "youtube_url": args.youtube_url}
    csv_path = args.csv or Path(args.output).with_suffix(".csv")
    write_csv(csv_path, men, women)
    Path(args.output).write_text(render_page(title, meta, links, men, women), encoding="utf-8")
    print(f"{csv_path}, {args.output}: {len(men)} men, {len(women)} women")


if __name__ == "__main__":
    main()
