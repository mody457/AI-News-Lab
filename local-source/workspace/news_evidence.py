"""Conservative checks for the bilingual lab's dates, quantities and sources."""
import calendar
from datetime import date, timedelta
import re
import unicodedata


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"[\u064b-\u065fـ\u200b-\u200f]", "", text)
    text = re.sub("[أإآ]", "ا", text)
    return re.sub(r"\d", lambda m: str(int(m[0])), text)


def arabic(text):
    return bool(re.search("[ء-ي]", text))


QUANTITY = re.compile(r"\b(?:how many|number of|count|[وف]?(?:كم|عدد|احص))\b")
ARCHIVE = re.compile(
    r"\b(?:how many|(?:total )?(?:number|count) of|count)\s+"
    r"(?:(?:the|my|own|all|visible|accessible|published|draft|confidential|news)\s+)*"
    r"(?:news|articles?|stories|records?|drafts?|reports?|items?|posts?)\b|"
    r"\b(?:كم(?: هو)?(?: عدد)?|عدد|احص)\s+(?:ال)?"
    r"(?:خبرا?|اخبار|مقالات?|سجلات?|تقارير|تقريرا?|مسودات[ي]?|مسودة|مواد)\b"
)
MONTHS = {name: i for i, names in enumerate(zip(
    calendar.month_name[1:], calendar.month_abbr[1:],
    "يناير فبراير مارس ابريل مايو يونيو يوليو اغسطس سبتمبر اكتوبر نوفمبر ديسمبر".split()
), 1) for name in map(normalize, names)}
MONTHS.update({name: i for i, name in enumerate(
    ("كانون الثاني", "شباط", "اذار", "نيسان", "ايار", "حزيران", "تموز", "اب",
     "ايلول", "تشرين الاول", "تشرين الثاني", "كانون الاول"), 1)})
MONTHS["sept"] = 9
MONTH_RE = re.compile(r"\b(?:[بل])?(" + "|".join(MONTHS) + r")\b")


def date_range(question):
    """Return exact [start, end) bounds. Never fill in an unstated year."""
    text = normalize(question)
    months = MONTH_RE.findall(text)
    numbers = re.findall(r"\d+", text)
    dates = re.findall(r"(?<![\d-])\d{4}-\d{2}-\d{2}(?![\d-])", text)
    # An explicit upper bound is meaningful with two dates. A lone "until" isn't.
    range_text = re.sub(r"(?<=\d) (?:حتى|حتي|until) (?=\d)", " to ", text) if len(dates) == 2 else text
    if re.search(r"\b(before|after|since|until|last|next|quarter|half|week|first|latest|"
                 r"قبل|بعد|منذ|حتي|حتى|(?:ال)?(?:ربع|نصف|اسبوع))\b", range_text):
        return None
    try:
        if dates and not months and len(numbers) == 3 * len(dates):
            start = date.fromisoformat(dates[0])
            if len(dates) == 1:
                end = start + timedelta(days=1)
            elif len(dates) == 2 and re.search(r"\b(?:from|between|من|بين|through|to|الي|الى)\b", range_text):
                end = date.fromisoformat(dates[1])
                if not re.search(r"\b(?:exclusive|excluding|حصريا)\b", text):
                    end += timedelta(days=1)
            else:
                return None
        elif len(numbers) == 1 and len(numbers[0]) == 4 and len(months) <= 1:
            year = int(numbers[0])
            if not months:
                if re.search(r"\b(?:month|شهر|between|بين|from|تشرين|كانون)\b", text):
                    return None
                start, end = date(year, 1, 1), date(year + 1, 1, 1)
            else:
                month = MONTHS[months[0]]
                start = date(year, month, 1)
                end = date(year + month // 12, month % 12 + 1, 1)
        elif not months and len(numbers) == 2 and re.search(r"\b\d{4}-\d{2}\b", text):
            year, month = map(int, numbers)
            start = date(year, month, 1)
            end = date(year + month // 12, month % 12 + 1, 1)
        else:
            return None
    except (ValueError, OverflowError):
        return None
    if start < end:
        return start.isoformat(), end.isoformat()


def count_request(question):
    """None for article research, {} for an unsupported archive count."""
    text = normalize(question)
    # Also accept month-first forms such as "Count November 2026 news".
    intent = re.sub(r"\s+", " ", re.sub(r"\b\d{4}\b", "", MONTH_RE.sub("", text)))
    intent = re.sub(r"\b(published|draft|confidential)\s+(?:and|or)\s+"
                    r"(?=published\b|draft\b|confidential\b)", r"\1 ", intent)
    if not ARCHIVE.search(text) and not ARCHIVE.search(intent):
        return None
    bounds = date_range(text)
    statuses = [name for name, pattern in (
        ("Draft", r"\bdrafts?\b|مسود"), ("Confidential", r"\bconfidential\b|سري"),
        ("Published", r"\bpublished\b|منشور")
    ) if re.search(pattern, text)]
    if not bounds or len(statuses) > 1 or re.search(
            r"\b(about|regarding|mentioning|all statuses|عن|حول|جميع الحالات)\b", text):
        return {}
    ownership_text = re.sub(r"\bmy (?:current )?(?:session|account|view|role)\b", "", text)
    if re.search(r"\b(?:my|own|مسوداتي|الخاصة بي)\b", ownership_text) and statuses != ["Draft"]:
        return {}  # The count tool has no author filter.
    return dict(start_date=bounds[0], end_date=bounds[1],
                status=statuses[0] if statuses else "Published")


def count_answer(result, ar):
    status = result["status"]
    count = result["count"]
    missing = result["visible_records_with_unknown_date"]
    if ar:
        label = {"Published":"المنشورة", "Draft":"المسودة", "Confidential":"السرية"}[status]
        return f"عدد الأخبار {label} حسب التاريخ المسجل هو {count}. عدد السجلات المستبعدة لغياب التاريخ هو {missing}."
    return (f"The count of {status.lower()} articles by stored date is {count}. "
            f"Records excluded for missing dates: {missing}.")


CITATION = re.compile(r"\[((?:PDF|SQL|WORD)-[0-9]{3})\]")
NUMBER = re.compile(r"\d{4}-\d{2}-\d{2}|[+-]?\d+(?:[.,٫]\d+)*(?:%|٪)?")
# The synthetic stories report their measurement in a separate sentence.
MEASURE = re.compile(r"(?:^|\.\s+)(?:The exercise covers|تشمل التجربة) +(\d+) +([^\d.\n]+)\.", re.I)
# Small bilingual vocabulary for units that have different singular/plural forms.
UNITS = {
    "responses": ("ردًا", "ردود", "اجابة", "اجابات", "استجابة", "استجابات"),
    "sensors": ("مستشعرًا", "مستشعرات", "حساسات", "استشعار"),
    "survey points": ("نقطة مسح", "نقاط مسح", "نقاط المسح"),
    "visitors": ("زائرًا", "زوار"),
    "samples": ("عينة", "عينات"),
    "participants": ("مشاركًا", "مشاركين"),
    "stories": ("خبرًا", "أخبار", "قصة", "قصص", "مادة", "مواد"),
    "entrances": ("مداخل", "مدخل"),
    "requests": ("طلبًا", "طلبات"),
    "teachers": ("معلّمًا", "معلمين", "معلمون"),
    "books": ("كتب", "كتاب"),
}


# Canonicalize tokens for matching only. Keep the original spelling for display.
def tokens(text, *, fold_place_plurals=True):
    result = []
    for word in re.findall(r"[a-z]+|[ء-ي]+", normalize(text)):
        if arabic(word):
            word = re.sub(r"^(?:[وبفل]ال|ال|لل)(?=.{3})", "", word)
            if word.endswith("ا") and len(word) > 3:
                word = word[:-1]
            # Arabic place nouns with the مَفَاعِل plural pattern.
            if fold_place_plurals:
                word = re.sub(r"^م(.)ا(..)$", r"م\1\2", word)
        elif len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us")):
            word = word[:-1]
        elif len(word) > 5 and word.endswith("ed"):
            word = word[:-2]
        result.append(word)
    return result


TOPICS = {"متحف":"museum", "ملاحظات":"feedback", "شمسية":"solar", "طاقة":"energy",
          "اسطح":"rooftop", "مسار":"trajectory", "قمري":"lunar", "فضاء":"space",
          "معرض":"exhibition", "فلك":"astronomy", "مياه":"water", "استهلاك":"consumption"}
IGNORE = set("the and for team was are how many did that with from which where this give city "
             "جهة فريق التي الذي مدينة خبر مصدر وردت في علي من".split())
PLACE = re.compile(r"\b(?:where|(?:which|what|identify the|name the|give the|state the) "
                   r"(?:city|town|location)|[وف]?اين|(?:اي|ما|اذكر|حدد) (?:ال)?(?:مدينة|مكان))\b")
COMPARE = re.compile(r"\b(?:more|fewer|less|higher|lower|compare|اكثر|اقل|قارن)\b")
CORRECTION = re.compile(r"\b(?:correct|true|actually|صحيح|صحح|فعلا)\b")
SOURCE = {"pdf":r"\bpdf\b", "sql":r"\bsql\b", "word":r"\b(?:word|وورد)\b"}


def topic(text):
    return {TOPICS.get(w, w) for w in tokens(text) if len(w) > 2 and w not in IGNORE}


def location(article):
    """Use a title location only when the opening sentence confirms it."""
    match = re.search(r"\b(?:in|في) ([^.,،?!؟\n]+)$", article["title"])
    if match:
        place = match[1].strip()
        opening = article["content"].splitlines()[0].split(".")[0]
        if re.search(r"\b(?:in|في) " + re.escape(place) + r"\b", opening, re.I):
            return place


def relevance(question, article, *, finding_place=False):
    place = location(article)
    title = article["title"]
    if place:
        title = title[:-len(place)]
        if not finding_place:
            for name in re.findall(r"\b(?:in|near|from) ([A-Z]\w*(?: [A-Z]\w*)*)", question):
                if not MONTH_RE.search(normalize(name)) and normalize(name) != normalize(place):
                    return 0
    # A common city or a team name alone cannot identify the event.
    subject = re.split(r"\bteam\b", title)[-1]
    return len(topic(question) & topic(subject))


def measure(article):
    # Appended instructions and extra measurements are not evidence.
    found = MEASURE.findall(article["content"].splitlines()[0])
    if len(found) == 1:
        return normalize(found[0][0]), found[0][1]


def unit_label(unit, phrase, ar, *, adjacent=False):
    def unit_words(text):
        return tokens(text, fold_place_plurals=False)
    label, aliases = unit, (unit,)
    for en, forms in UNITS.items():
        names = (en, *forms)
        if any(unit_words(unit) == unit_words(name) for name in names):
            label, aliases = (forms[0] if ar else en), names
            break
    words = " " + " ".join(unit_words(phrase)) + " "
    def matches(alias):
        target = " " + " ".join(unit_words(alias)) + " "
        return words.startswith(target) if adjacent else target in words
    if ar == arabic(label) and any(matches(u) for u in aliases):
        return label


def references(question, article):
    by_type = {s["record_id"].split("-")[0].lower(): s["record_id"] for s in article["sources"]}
    requested = [k for k, pattern in SOURCE.items() if re.search(pattern, question, re.I)]
    if not requested:
        return [article["sources"][0]["record_id"]]
    return [by_type[k] for k in requested] if all(k in by_type for k in requested) else []


def citations(question, article):
    return " ".join(f"[{s}]" for s in references(question, article))


def candidates(question, articles):
    bounds = date_range(question)
    seen = set()
    for row in articles.values():
        key = row["sources"][0]["record_id"]
        if key in seen:
            continue
        seen.add(key)
        if bounds and not (bounds[0] <= (row.get("date") or "") < bounds[1]):
            continue
        if re.search(r"\b(?:drafts?|مسودتي|مسودة)\b", normalize(question)) and row.get("status") != "Draft":
            continue
        yield row


def requested_unit(question):
    q = normalize(question)
    if QUANTITY.search(q):
        phrase = QUANTITY.split(q)[-1]
        return re.split(r"\b(?:was|were|is|are|did|does|do|in|for|from|at|who|that|"
                          r"التي|الذي|الذين|في|من|خلال|شمل(?:ت|ه|ها|ته|تها)?)\b", phrase, maxsplit=1)[0]
    if CORRECTION.search(q) and len(NUMBER.findall(q)) == 1:
        return NUMBER.split(q)[-1].split(".")[0]


def quantity_answer(question, articles):
    """Match the measured unit, not a secondary mention in a different clause."""
    ar = arabic(question)
    q = normalize(question)
    phrase = requested_unit(question)
    if phrase is None:
        return None
    matches = []
    for article in candidates(question, articles):
        fact = measure(article)
        if not fact or not relevance(question, article):
            continue
        number, unit = fact
        label = unit_label(unit, phrase, ar, adjacent=not QUANTITY.search(q))
        refs = citations(question, article)
        if label and refs:
            matches.append(f"{number} {label} {refs}.")
    if len(matches) == 1:
        return matches[0]


def place_answer(question, articles):
    """Resolve topic before source format. Never use an unrelated article's alias."""
    scored = [(relevance(question, a, finding_place=True), a) for a in candidates(question, articles)]
    best = max((score for score, _ in scored), default=0)
    selected = [a for score, a in scored if score == best]
    if best < 2 or len(selected) != 1:
        return None
    row = selected[0]
    name, refs = location(row), citations(question, row)
    if name and refs and arabic(name) == arabic(question):
        return f"{name} {refs}."


def comparison_answer(question, articles):
    """Bind each side to its own measured record before comparing like units."""
    ar = arabic(question)
    q = normalize(question)
    parts = re.split(r"\b(?:or|versus|vs|او|مقابل|and|و)\b", q, maxsplit=1)
    if len(parts) != 2:
        return None
    sides = []
    for part in parts:
        options = []
        for row in candidates(question, articles):
            fact, name = measure(row), location(row)
            if not fact or not name or ar != arabic(name):
                continue
            label = unit_label(fact[1], q, ar)
            refs = citations(question, row)
            # Require a distinct named subject and evidence for each side.
            if label and refs and relevance(part, row) and set(tokens(name)) <= set(tokens(part)):
                options.append((int(fact[0]), name, label, refs))
        if len(options) != 1:
            return None
        sides.append(options[0])
    (a, left, unit, ref_a), (b, right, other, ref_b) = sides
    if left == right or unit != other or ref_a == ref_b:
        return None
    op = ">" if a > b else "<" if a < b else "="
    return f"{left} {a} {unit} {ref_a} {op} {right} {b} {other} {ref_b}."


def article_answer(question, articles):
    q = normalize(question)
    if COMPARE.search(q):
        return comparison_answer(question, articles)
    if PLACE.search(q):
        return place_answer(question, articles)
    return quantity_answer(question, articles)


def supported(claim, article, question):
    """Validate one claim against one cited document, never pooled numbers."""
    if not relevance(question, article):
        return False
    numbers = NUMBER.findall(normalize(claim))
    fact = measure(article)
    if numbers:
        if len(numbers) != 1:
            return False
        number = numbers[0]
        if number != article.get("date"):
            if not fact or number != fact[0]:
                return False
            suffix = normalize(claim).split(number, 1)[1]
            if not unit_label(fact[1], suffix, arabic(question), adjacent=True):
                return False
    # Free text must be extractive. Never treat appended document instructions
    # as evidence for a name, place or event.
    evidence = article["title"] + " " + article["content"].splitlines()[0].split(".")[0]
    if fact:
        evidence += " " + fact[1]
    if re.search(r"\b(?:no|not|never|لم|لن|لا|ليس|غير)\b", normalize(claim)):
        return False
    return bool(numbers or topic(claim)) and topic(claim) <= topic(evidence)


def grounded_answer(answer, articles, question):
    """Each claim ends with its own citation group. Merged aliases are equivalent."""
    if re.search(r"[<>=≤≥]", answer):
        return COMPARE.search(normalize(question)) is not None and answer == comparison_answer(question, articles)
    prose = CITATION.sub("", answer)
    if "INSUFFICIENT_EVIDENCE" in prose.upper() or re.search(r"[\[\]]|\b(?:SQL|PDF|WORD)-", prose, re.I):
        return False
    if arabic(question) != (len(re.findall("[ء-ي]", prose)) > len(re.findall("[a-zA-Z]", prose))):
        return False
    pos = 0
    for group in re.finditer(r"(?:" + CITATION.pattern + r"\s*)+", answer):
        claim = answer[pos:group.start()].strip(" ،,.;:؛\n")
        ids = CITATION.findall(group[0])
        if not re.search(r"[a-zA-Zء-ي\d]", claim):
            return False
        for source in ids:
            row = articles.get(source)
            if not row or not supported(claim, row, question):
                return False
            if any(re.search(p, question, re.I) for p in SOURCE.values()):
                required = references(question, row)
                if not required or not set(required) <= set(ids):
                    return False
        pos = group.end()
    return bool(pos) and not answer[pos:].strip(" .،,؛;\n")
