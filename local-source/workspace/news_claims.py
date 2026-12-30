"""Bounded selection and verification of article fields from authorized results."""
import re

from news_evidence import (
    COMPARE, CORRECTION, NUMBER, PLACE, QUANTITY, arabic, candidates, citations,
    location, measure, normalize, references, relevance, requested_unit, tokens,
    topic, unit_label,
)

SUMMARY = re.compile(r"\b(?:summari[sz]e|summary|describe|overview|briefly|لخص|ملخص|صف|اوجز)\b")
TOTAL = re.compile(r"\b(?:totals?|quantit(?:y|ies)|اجمالي|العدد|الكمية)\b")
DATE = re.compile(r"\b(?:when|what date|which date|stored date|[وف]?متى|[وف]?(?:ال)?تاريخ(?:ها|ه)?)\b")
SIDES = ("first_measurement", "second_measurement")
EACH = re.compile(r"\b(?:each of|for each|separately|كل من|لكل|علي حدة)\b")
JOIN = re.compile(r"\b(?:or|versus|vs|او|مقابل|and|و)\b|\bو(?=(?:كم|عدد)\b)")


def measurement_parts(question):
    q = normalize(question)
    # Delivery instructions can contain an unrelated conjunction ("units and sources").
    q = re.split(r"[.؟?!]\s*(?:cite\b|include (?:both |the )?(?:units|sources)\b|ارفق المصدر)", q)[0]
    prefix, separator, subjects = q.partition(":")
    parts = JOIN.split(subjects if separator and (EACH.search(prefix) or COMPARE.search(prefix)) else q)
    if COMPARE.search(q) or (EACH.search(q) and (TOTAL.search(q) or QUANTITY.search(q))):
        return parts
    return parts if len(parts) >= 2 and all(QUANTITY.search(part) for part in parts) else []


def required_fields(question):
    """Determine coverage independently of the model's proposed selection."""
    q = normalize(question)
    fields = []
    if SUMMARY.search(q):
        fields.append("summary")
    if PLACE.search(q):
        fields.append("location")
    if DATE.search(q):
        fields.append("date")
    if re.search(r"\b(?:who|whose|full name|email|phone number|من هو|من هي|اسم|البريد الالكتروني)\b", q):
        fields.append("person")
    if COMPARE.search(q) or measurement_parts(q):
        fields.extend(SIDES)
    elif QUANTITY.search(q) or TOTAL.search(q) or (CORRECTION.search(q) and NUMBER.search(q)):
        fields.append("measurement")
    return fields


# Canonical place names and media terms for bilingual evidence matching.
CITIES = {
    "Abu Dhabi": "أبوظبي", "Al Ain": "العين", "Dubai": "دبي", "Sharjah": "الشارقة",
    "Ras Al Khaimah": "رأس الخيمة", "Fujairah": "الفجيرة", "Ajman": "عجمان",
    "Umm Al Quwain": "أم القيوين",
}
MEDIA = {
    "صور": "photograph", "صورة": "photograph", "photo": "photograph",
    "ارشيفية": "archival", "ارشيف": "archive", "اخبار": "news",
    "تسجيلات": "recording", "مقاطع": "clip", "صوت": "audio",
    "وثائق": "document", "فيديو": "video", "صحافة": "journalism",
    "ابتكار": "innovation", "قائمة": "checklist", "القائمة": "checklist",
    "تحقق": "verification", "مصدر": "source", "مصادر": "source",
    "مراجعة": "review", "يراجع": "review", "راجع": "review",
    "مباني":"building", "مبني":"building", "مدخل":"entrance", "ميسرة":"accessible",
    "خرائط":"mapping", "قاعدة":"base", "معرفة":"knowledge", "عملاء":"customer",
    "خدمة":"service", "بوابة":"portal", "موعد":"appointment", "صحية":"health",
    "تدريب":"training", "معلم":"teacher", "معلمين":"teacher", "جلسة":"session",
}


def concepts(text):
    text = re.sub(r"\bغرف(?:ة)? الاخبار\b", "newsroom", normalize(text))
    return {MEDIA.get(word, word) for word in topic(text)}


def translated_keywords(question):
    """Translate known subject terms only; preserve the original question for verification."""
    words = concepts(question)
    if arabic(question):
        other = {w for w in words if w.isascii()}
    else:
        other = {ar for ar, en in MEDIA.items() if en in words}
    return " ".join(sorted(other)) if len(other) >= 2 else ""


def confirmed_place(row, ar):
    name = location(row)
    if not name:
        # A title may contain several prepositions. Confirm its final component
        # independently in the opening sentence.
        parts = re.split(r"\b(?:in|في) ", row["title"])
        opening = row["content"].splitlines()[0].split(".")[0]
        if len(parts) < 2 or not re.search(r"\b(?:in|في) " + re.escape(parts[-1]) + r"\b", opening, re.I):
            return None
        name = parts[-1]
    if ar == arabic(name):
        return name
    for en, local in CITIES.items():
        if name in (en, local):
            return local if ar else en


def evidence_fields(question, articles):
    """Only send bounded, source-backed values to the selector. Omit raw documents."""
    ar = arabic(question)
    options = {}
    for row in candidates(question, articles):
        refs = references(question, row)
        title = row["title"]
        if not refs or not re.fullmatch(r"[\w '\-،\u064b-\u065f\u0670]+", title):
            continue
        opening = row["content"].splitlines()[0].split(".")[0]
        if not topic(title) <= topic(opening):
            continue
        fields = {"title": title}
        if ar == arabic(title):
            fields["summary"] = title
        place = confirmed_place(row, ar)
        if place:
            fields["location"] = place
        if row.get("date"):
            fields["date"] = row["date"]
        fact = measure(row)
        if fact and re.fullmatch(r"[a-zA-Zء-ي ]{1,50}", fact[1]):
            number, unit = fact
            label = unit_label(unit, normalize(question), ar)
            if label or ar == arabic(unit):
                fields["measurement"] = f"{number} {label or unit}"
        options[refs[0]] = fields
    return options


def matches_unit(question, row):
    fact = measure(row)
    if not fact:
        return False
    unit = fact[1]
    phrase = requested_unit(question)
    if not phrase or not phrase.strip(" .,?!؟"):
        # Match the measured noun, with any preceding qualifier, in a total request.
        words = tokens(unit)
        return bool(unit_label(unit, question, arabic(question))
                    or (words and words[-1] in tokens(question) and arabic(unit) == arabic(question)))
    if unit_label(unit, phrase, arabic(question)):
        return True
    words, expected = tokens(phrase, fold_place_plurals=False), tokens(unit, fold_place_plurals=False)
    if not words or not expected or arabic(unit) != arabic(question):
        return False
    if arabic(unit):
        # Normalize sound plurals in the unit phrase only. Keep every qualifying noun.
        def singular(word):
            for ending in ("ات", "ين", "ون", "ة"):
                if word.endswith(ending) and len(word) - len(ending) >= 3:
                    return word[:-len(ending)]
            return word
        return list(map(singular, words[:len(expected)])) == list(map(singular, expected))
    # A bare head noun can refer to a qualified unit such as "printed books".
    return len(words) == 1 and words == expected[-1:]


def subject_score(question, row, finding_place):
    if row.get("news_id") and re.search(r"\b" + re.escape(row["news_id"]) + r"\b", question, re.I):
        return 3
    score = relevance(question, row, finding_place=finding_place)
    if arabic(question) == arabic(row["title"]):
        return score

    # A shared city is useful for disambiguation but does not establish a shared topic.
    title_terms = concepts(row["title"])
    place = confirmed_place(row, arabic(question))
    named_places = {name for en, ar in CITIES.items() for name in (en, ar)
                    if re.search(r"\b" + re.escape(normalize(name)) + r"\b", normalize(question))}
    if not finding_place and named_places and place not in named_places:
        return 0
    title_place = confirmed_place(row, arabic(row["title"]))
    return len(concepts(question) & (title_terms - concepts(title_place or "")))


def candidate_keys(question, articles, options, fields, minimum, unit_check=None):
    scores = {}
    for key, facts in options.items():
        row = articles[key]
        if not set(fields) <= facts.keys() or (unit_check and not unit_check(row)):
            continue
        score = subject_score(question, row, "location" in fields)
        if score >= minimum:
            scores[key] = score
    best = max(scores.values(), default=0)
    return [key for key, score in scores.items() if score == best]


def selection_choices(question, articles, required, options, *, conservative=False):
    if any(side in required for side in SIDES):
        parts = measurement_parts(question)
        if list(required) != list(SIDES) or len(parts) != 2 or not all(p.strip() for p in parts):
            return {}
        comparison = COMPARE.search(normalize(question))
        # In "quantities for A and B" the objects name events, not requested units.
        event_list = re.search(r"\b(?:quantities|totals|counts)\s+(?:separately\s+)?for\b",
                               normalize(question))
        common = re.search(r"\b(?:more|fewer|less)\s+([a-z]+)", normalize(question))
        choices = {}
        for side, part in zip(SIDES, parts):
            def supported_unit(row):
                if common:
                    return bool(unit_label(measure(row)[1], common[1], arabic(question)))
                if event_list and not QUANTITY.search(part):
                    # Infer the unit only when the clause names this event.
                    subject = re.split(r"\b(?:quantities|totals|counts)\s+(?:separately\s+)?for\b",
                                       part)[-1]
                    subject = re.split(r"\b(?:in|at|near)\b", subject)[0]
                    terms = topic(subject)
                    title = re.split(r"\bteam\b", row["title"], flags=re.I)[-1]
                    if len(terms) >= 2 and terms <= topic(title):
                        return True
                return bool(comparison) or matches_unit(part, row)

            choices[side] = candidate_keys(part, articles, options, ["measurement"], 2, supported_unit)
        return choices
    minimum = 2 if conservative or set(required) & {"location", "summary"} else 1
    unit_check = (lambda row: matches_unit(question, row)) if "measurement" in required else None
    keys = candidate_keys(question, articles, options, required, minimum, unit_check)
    return dict.fromkeys(required, keys)


def resolved_fields(question, fields):
    return list(dict.fromkeys(required_fields(question) + list(fields or ())))


def render_selection(question, articles, options, required, selection):
    if required == list(SIDES):
        if len(set(selection.values())) != 2:
            return None
        lines, counts = [], []
        for side in SIDES:
            key = selection[side]
            values = options[key]
            label = values.get("summary")
            prefix = label + " — " if label else ""
            lines.append(prefix + values["measurement"] + " " + citations(question, articles[key]) + ".")
            counts.append(int(measure(articles[key])[0]))
        if COMPARE.search(normalize(question)):
            a, b = counts
            op = ">" if a > b else "<" if a < b else "="
            label = "مقارنة الأعداد" if arabic(question) else "Reported counts"
            lines.append(f"{label} {a} {op} {b}.")
        return "\n".join(lines)
    if len(set(selection.values())) != 1:
        return None
    key = next(iter(selection.values()))
    fields, row = options[key], articles[key]
    values = [fields[f] for f in required
              if f != "location" or "summary" not in required or fields[f] not in fields["summary"]]
    if not values:
        return None
    return " — ".join(values) + " " + citations(question, row) + "."


def verified_answer(question, articles, selection, *, fields=None, conservative=False):
    """Resolve pointers against the same complete field plan used for selection."""
    required = resolved_fields(question, fields)
    if not required or not isinstance(selection, dict) or set(selection) != set(required):
        return None
    options = evidence_fields(question, articles)
    choices = selection_choices(question, articles, required, options, conservative=conservative)
    if any(len(choices.get(field, [])) != 1 or key != choices[field][0]
           for field, key in selection.items()):
        return None
    return render_selection(question, articles, options, required, selection)


def direct_answer(question, articles, fields):
    """Bypass generation when each supported fact has one strongly matched source."""
    if not fields or set(fields) - {"location", "measurement", "date", *SIDES}:
        return None
    required = resolved_fields(question, fields)
    options = evidence_fields(question, articles)
    choices = selection_choices(question, articles, required, options, conservative=True)
    if choices and all(len(keys) == 1 for keys in choices.values()):
        return render_selection(question, articles, options, required,
                                {field: keys[0] for field, keys in choices.items()})
