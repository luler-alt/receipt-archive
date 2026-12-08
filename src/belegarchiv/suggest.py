"""Field suggestions from recognised text (Swiss receipts and invoices).

``suggest_fields(text)`` proposes ``belegdatum``, ``betrag``, ``waehrung``,
``mwst_betrag``, ``mwst_satz`` and ``lieferant``, each with a confidence
(0..1), the source line(s) it came from, a German reason and alternatives.
These are **suggestions only**: the user confirms or corrects them in the
form before archiving; nothing here is ever written into a manifest by itself.

The rules are deliberately simple and explainable (no machine learning) and
robust against OCR noise:

* **Amounts**: Swiss and German notations ``389.90``, ``389,90``,
  ``1'099.95``, ``1’099.95``, ``1.099,95``, ``389.-``; dates, times, UID
  numbers and percentages are not taken for amounts.
* **Total**: scored per occurrence - keyword on the line (``TOTAL``,
  ``Total CHF``, ``Gesamtbetrag``, ``Rechnungsbetrag``, ``Betrag``,
  ``zu zahlen``, ``Montant``, ``TTC``…) or on the line above, payment words
  (TWINT, Karte, Bar…), currency on the line; lines like ``Zwischentotal``,
  ``Sie sparen``, ``Rückgeld``, ``Saldo`` count against. Repeated values
  (receipts print the total several times: total, payment, card slip, VAT
  table) and being the largest amount add to the score.
* **VAT**: a known Swiss rate r (8.1/2.6/3.8 %, before 2024 7.7/2.5/3.7 %)
  is accepted with high confidence when an amount equal to
  ``total * r / (100 + r)`` occurs in the text (VAT included in the total, as
  on Swiss receipts); otherwise the amount/rate on a ``MWST``/``MwSt``/``TVA``
  /``IVA``/``VAT`` line is used with lower confidence.
* **Date**: ``05.12.2026``, ``05.12.26``, ``2026-12-05``, ``5. Dezember
  2026`` (German/French/English month names); keyword ``Datum``/``Date`` on
  the line raises, ``fällig``/``zahlbar bis``/``échéance`` lowers the score;
  implausible years and future dates are penalised.
* **Lieferant**: a known Swiss retailer/brand or web domain, the company name
  in front of a UID number (``MUSTER HANDEL AG, CHE-123.456.789 MWST``), a
  line with a legal form (AG, GmbH, Sàrl, SA, Genossenschaft…), or as last
  resort the first wordy line at the top.

``rank_known_names`` (Phase 4, GUI) ranks Lieferanten the user entered
before that fit the recognised text above the raw OCR supplier suggestion.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

FIELDS = ("belegdatum", "betrag", "waehrung", "mwst_betrag", "mwst_satz", "lieferant")

# Current Swiss VAT rates first (since 2024), then the rates of 2018-2023.
SWISS_VAT_RATES = (Decimal("8.1"), Decimal("2.6"), Decimal("3.8"), Decimal("7.7"), Decimal("2.5"), Decimal("3.7"))
_CURRENT_RATES = set(SWISS_VAT_RATES[:3])

_CENT = Decimal("0.01")

# --------------------------------------------------------------- patterns

_AMOUNT_RE = re.compile(
    r"""
    (?<![\d'’.,])                              # not inside a longer number
    (?P<int>\d{1,3}(?:['’]\d{3})+              # 1'099 / 1’099
          |\d{1,3}(?:\.\d{3})+(?=,\d{2}(?!\d)) # 1.099 (only before ,95)
          |\d+)
    (?:(?P<sep>[.,])(?P<dec>\d{2})             # .95 / ,95
      |\.(?P<dash>[-–—]{1,2}))                 # 649.- / 649.--
    (?!\d)(?![.,]\d)                           # not a date like 28.11.2026
    (?!\s?%)                                   # not a percentage
    """,
    re.VERBOSE,
)
_NUM_DATE_RE = re.compile(r"(?<![\d.])(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})(?![\d])")
_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_MONTHS = {
    # German
    "januar": 1, "jan": 1, "februar": 2, "feb": 2, "märz": 3, "maerz": 3, "mär": 3, "april": 4, "apr": 4,
    "mai": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sept": 9,
    "sep": 9, "oktober": 10, "okt": 10, "november": 11, "nov": 11, "dezember": 12, "dez": 12,
    # French
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "juin": 6, "juillet": 7, "août": 8,
    "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
    # English
    "january": 1, "february": 2, "march": 3, "may": 5, "june": 6, "july": 7, "october": 10, "oct": 10,
    "december": 12, "dec": 12,
}  # fmt: skip
_TEXT_DATE_RE = re.compile(
    r"(?<!\d)(\d{1,2})\.?\s*(" + "|".join(sorted(map(re.escape, _MONTHS), key=len, reverse=True)) + r")\.?\s+(\d{4})(?!\d)",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"(?<!\d)\d{1,2}\s?:\s?\d{2}(?!\d)")

_TOTAL_STRONG = re.compile(
    r"\b(total|totalbetrag|gesamt|gesamtbetrag|gesamtsumme|summe|rechnungsbetrag|endbetrag|zahlbetrag"
    r"|zu\s+zahlen|zu\s+bezahlen|betrag\s+chf|montant(\s+total)?|total\s+ttc|à\s+payer|a\s+payer"
    r"|amount\s+due|grand\s+total|totale)\b",
    re.IGNORECASE,
)
_TOTAL_WEAK = re.compile(
    r"\b(betrag|bezahlt|twint|karte|kreditkarte|debitkarte|visa|mastercard|maestro|postfinance|v\s?pay"
    r"|eft|purchase|bar|cash|payé|paiement)\b",
    re.IGNORECASE,
)
_NOT_TOTAL = re.compile(
    r"(zwischen\s?total|zwischen\s?summe|sub\s?-?total|sous-total|rabatt|sie\s+sparen|gespart|rückgeld"
    r"|wechselgeld|retour|gegeben|erhalten|saldo|punkte|supercard|cumulus|exkl|excl|netto|ohne\s+mwst"
    r"|hors\s+tva|trinkgeld|depot|pfand)",
    re.IGNORECASE,
)
_VAT_WORD = re.compile(r"\b(mwst|mw\.?\s?st|mehrwertsteuer|tva|iva|vat|ust)\b", re.IGNORECASE)
_RATE_RE = re.compile(r"(?<![\d.,])(\d{1,2}(?:[.,]\d{1,2})?)\s?%")
_DATE_WORD = re.compile(
    r"\b(datum|rechnungsdatum|belegdatum|kaufdatum|verkaufsdatum|date|rechnung\s+vom|facture\s+du|du)\b",
    re.IGNORECASE,
)
_DUE_WORD = re.compile(
    r"(fällig|faellig|zahlbar|zahlungsfrist|frist|valuta|échéance|echeance|payable|lieferdatum|leistung"
    r"|gültig|gueltig|garantie|bis\s)",
    re.IGNORECASE,
)
_CURRENCIES = {"CHF": "CHF", "SFR": "CHF", "SFR.": "CHF", "FR.": "CHF", "EUR": "EUR", "€": "EUR", "USD": "USD",
               "US$": "USD", "$": "USD", "GBP": "GBP", "£": "GBP"}  # fmt: skip
_CURRENCY_RE = re.compile(r"(?<![A-Za-z])(CHF|SFr\.?|Fr\.|EUR|USD|GBP|US\$|€|\$|£)(?![A-Za-z])", re.IGNORECASE)
_UID_RE = re.compile(r"CHE[-\s.]?\d{3}[.\s]?\d{3}[.\s]?\d{3}", re.IGNORECASE)
_UID_LABEL_RE = re.compile(
    r"(\b(mwst|mwst-?nr|mwst-?nummer|uid|uid-?nr|tva|n[°o]\s*tva|iva|vat|ust-?id|nr|no|nummer)\b[\s.:#-]*)+$",
    re.IGNORECASE,
)
_LEGAL_FORM_RE = re.compile(
    r"\b(AG|GmbH|Sàrl|Sarl|SA|S\.A\.|Genossenschaft|Société\s+coopérative|KlG|Kollektivgesellschaft|Ltd|Inc|SE|GmbH\s*&\s*Co\.?\s*KG|KG)\b"
)

# Distinctive Swiss retailers/brands (display name). Generic words that are
# also brands ("Post", "Salt", "Spar") are left out on purpose.
KNOWN_SUPPLIERS = (
    "Interdiscount", "Digitec", "Galaxus", "Brack.ch", "Microspot", "MediaMarkt", "Melectronics",
    "Steg Electronics", "Mobilezone", "Fnac", "Coop", "Migros", "Migrolino", "Denner", "Lidl", "Aldi",
    "Manor", "Jumbo", "Hornbach", "Bauhaus", "Landi", "Volg", "IKEA", "Conforama", "Ochsner Sport",
    "Decathlon", "SBB", "PostFinance", "Swisscom", "Sunrise", "Apple", "Microsoft", "Google", "Amazon",
    "Zalando", "Valora", "Orell Füssli", "Ex Libris", "Office World", "Lyreco", "Hostpoint", "Infomaniak",
    "Cyon", "Dosenbach", "Tamoil", "Socar", "Agrola", "Avia", "Migrol", "Coop Pronto", "Lipo", "Pfister",
    "Micasa", "Do it + Garden", "Toppreise", "Brack",
)  # fmt: skip
_DOMAIN_RE = re.compile(r"\b(?:www\.)?([a-z0-9][a-z0-9-]{2,30})\.(ch|com|de|li|at|fr|it|net|org|swiss)\b", re.IGNORECASE)
_IGNORED_DOMAINS = {"twint", "google", "facebook", "instagram", "paypal", "youtube", "linkedin", "admin", "estv"}
_HEADER_WORDS = re.compile(
    r"^(rechnung|quittung|beleg|kassenbon|kassenzettel|facture|ticket|receipt|lieferschein|offerte"
    r"|datum|date|seite|page|tel|telefon|fax|e-?mail|www|mwst|uid)\b",
    re.IGNORECASE,
)


# ------------------------------------------------------------ data types


@dataclass
class Suggestion:
    """One proposed field value. ``value`` is in the archive's input format."""

    field: str
    value: str
    confidence: float
    snippet: str  # source line(s) the value was taken from
    reason: str  # German, short
    alternatives: list[tuple[str, float]] = field(default_factory=list)


@dataclass
class Suggestions:
    """All suggestions for one text; missing fields could not be determined."""

    fields: dict[str, Suggestion] = field(default_factory=dict)

    def get(self, name: str) -> Suggestion | None:
        return self.fields.get(name)

    def values(self) -> dict[str, str]:
        """Field name -> suggested value (for pre-filling a form)."""
        return {name: s.value for name, s in self.fields.items()}


@dataclass
class _Line:
    index: int
    text: str


@dataclass
class _Amount:
    value: Decimal
    line: _Line
    start: int
    raw: str


# --------------------------------------------------------------- helpers


def _lines(text: str) -> list[_Line]:
    out = []
    for raw in text.replace("\f", "\n").split("\n"):
        stripped = " ".join(raw.split())
        if stripped:
            out.append(_Line(len(out), stripped))
    return out


def parse_amount(text: str) -> Decimal | None:
    """Parse one amount in Swiss/German notation (``1'099.95``, ``649,95``, ``1.099,95``, ``649.-``)."""
    match = _AMOUNT_RE.fullmatch(text.strip())
    return _amount_value(match) if match else None


def _amount_value(match: re.Match[str]) -> Decimal | None:
    integer = match["int"].replace("'", "").replace("’", "").replace(".", "")
    decimals = "00" if match["dash"] else match["dec"]
    try:
        return Decimal(f"{integer}.{decimals}")
    except InvalidOperation:
        return None


def _amounts(lines: list[_Line]) -> list[_Amount]:
    found = []
    for line in lines:
        # UID numbers and phone numbers must not produce amounts.
        masked = _UID_RE.sub(lambda m: " " * len(m.group()), line.text)
        for match in _AMOUNT_RE.finditer(masked):
            value = _amount_value(match)
            if value is not None and value > 0:
                found.append(_Amount(value, line, match.start(), match.group()))
    return found


def _fmt_amount(value: Decimal) -> str:
    return format(value.quantize(_CENT), "f")


def _fmt_rate(value: Decimal) -> str:
    return format(value.normalize(), "f")  # 8.10 -> "8.1", 19 -> "19" (as manifest.parse_rate)


def _confidence(score: float, scale: float = 6.0) -> float:
    """Map a rule score to 0.05..0.95 (monotonic, saturating)."""
    return round(max(0.05, min(0.95, score / scale)), 2)


def _snippet(*lines: _Line) -> str:
    return " | ".join(line.text[:100] for line in lines)


# ------------------------------------------------------------------ total


def _suggest_total(lines: list[_Line], amounts: list[_Amount]) -> tuple[Suggestion | None, _Amount | None]:
    if not amounts:
        return None, None
    by_line = defaultdict(list)
    for amount in amounts:
        by_line[amount.line.index].append(amount)
    scores: dict[Decimal, float] = defaultdict(float)
    best_occ: dict[Decimal, tuple[float, _Amount, str]] = {}
    counts: dict[Decimal, int] = defaultdict(int)
    excluded_values: set[Decimal] = set()
    for amount in amounts:
        text = amount.line.text
        score = 0.0
        reasons = []
        strong = _TOTAL_STRONG.search(text)
        if strong and not _NOT_TOTAL.search(text):
            score += 3.0
            reasons.append(f"Zeile mit '{strong.group().strip()}'")
            if strong.start() < amount.start:
                score += 0.5
        elif amount.line.index > 0:
            prev = lines[amount.line.index - 1]
            prev_strong = _TOTAL_STRONG.search(prev.text)
            if prev_strong and not _NOT_TOTAL.search(prev.text) and prev.index not in by_line:
                score += 2.0  # label on the line above the value
                reasons.append(f"unter '{prev_strong.group().strip()}'")
        if _TOTAL_WEAK.search(text) and not _NOT_TOTAL.search(text):
            score += 1.0
            reasons.append("Zahlungszeile")
        if _NOT_TOTAL.search(text):
            score -= 3.0
            excluded_values.add(amount.value)
        if _CURRENCY_RE.search(text):
            score += 0.5
        counts[amount.value] += 1
        if amount.value not in best_occ or score > best_occ[amount.value][0]:
            best_occ[amount.value] = (score, amount, ", ".join(reasons))
    largest = max((a.value for a in amounts if a.value not in excluded_values), default=None)
    for value, (score, _, _) in best_occ.items():
        total = score + min(2.0, 0.5 * (counts[value] - 1))
        if value == largest:
            total += 0.5
        scores[value] = total
    ranked = sorted(scores.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    value, score = ranked[0]
    _, occurrence, reason = best_occ[value]
    parts = [reason] if reason else []
    if counts[value] > 1:
        parts.append(f"{counts[value]}× im Text")
    if value == largest:
        parts.append("grösster Betrag")
    suggestion = Suggestion(
        "betrag",
        _fmt_amount(value),
        _confidence(score),
        _snippet(occurrence.line),
        "; ".join(parts) or "einziger Betrag",
        [(_fmt_amount(v), _confidence(s)) for v, s in ranked[1:4]],
    )
    return suggestion, occurrence


# --------------------------------------------------------------- currency


def _suggest_currency(lines: list[_Line], total: _Amount | None) -> Suggestion:
    if total is not None:
        for line in (total.line, *(lines[total.line.index - 1 : total.line.index])):
            match = _CURRENCY_RE.search(line.text)
            if match:
                code = _CURRENCIES.get(match.group(1).upper(), "CHF")
                return Suggestion("waehrung", code, 0.9, _snippet(line), "Währung beim Gesamtbetrag")
    counts: dict[str, int] = defaultdict(int)
    first: dict[str, _Line] = {}
    for line in lines:
        for match in _CURRENCY_RE.finditer(line.text):
            code = _CURRENCIES.get(match.group(1).upper(), "CHF")
            counts[code] += 1
            first.setdefault(code, line)
    if counts:
        code = max(counts, key=lambda c: counts[c])
        return Suggestion("waehrung", code, 0.7, _snippet(first[code]), f"häufigste Währung ({counts[code]}×)")
    return Suggestion("waehrung", "CHF", 0.3, "", "keine Währung erkannt, Standard CHF")


# -------------------------------------------------------------------- VAT


def _rate_in_text(lines: list[_Line], rate: Decimal) -> _Line | None:
    """Line where the rate is written (8.1 / 8.10 / 8,1 / 8.1 %)."""
    pattern = re.compile(
        r"(?<![\d.,])" + str(int(rate)) + r"[.,]" + str(rate).split(".")[1] + r"0?(?![\d])"
    )
    for line in lines:
        if pattern.search(line.text):
            return line
    return None


def _suggest_vat(lines: list[_Line], amounts: list[_Amount], total: Decimal | None) -> list[Suggestion]:
    values = {a.value: a for a in amounts}
    # 1) Consistency: VAT included in the total at a known Swiss rate.
    if total is not None:
        candidates = []
        for rate in SWISS_VAT_RATES:
            expected = (total * rate / (Decimal(100) + rate)).quantize(_CENT, ROUND_HALF_UP)
            for delta in (Decimal(0), _CENT, -_CENT):
                hit = values.get(expected + delta)
                if hit is not None and hit.value != total:
                    written = _rate_in_text(lines, rate)
                    score = 4.0 + (1.5 if written else 0) + (0.5 if rate in _CURRENT_RATES else 0) - (0.5 if delta else 0)
                    candidates.append((score, rate, hit, written))
                    break
        if candidates:
            score, rate, hit, written = max(candidates, key=lambda c: c[0])
            src = (hit.line, written) if written and written is not hit.line else (hit.line,)
            reason = f"= {_fmt_amount(total)} × {rate} / {100 + rate} (MWST im Total enthalten)"
            return [
                Suggestion("mwst_betrag", _fmt_amount(hit.value), _confidence(score), _snippet(*src), reason),
                Suggestion(
                    "mwst_satz",
                    _fmt_rate(rate),
                    _confidence(score + (0 if written else -1)),
                    _snippet(written or hit.line),
                    "Satz im Text gefunden und rechnerisch bestätigt" if written else "rechnerisch bestätigt",
                ),
            ]
    # 2) Keyword lines: "MWST 8.1% 29.22", "inkl. 8.1% MwSt", "TVA 7.7 %".
    out: list[Suggestion] = []
    for line in lines:
        if not _VAT_WORD.search(line.text):
            continue
        window = [line] + lines[line.index + 1 : line.index + 2]
        if not any(s.field == "mwst_satz" for s in out):
            for candidate in window:
                rate_match = _RATE_RE.search(candidate.text)
                if rate_match:
                    try:
                        rate = Decimal(rate_match.group(1).replace(",", "."))
                    except InvalidOperation:
                        continue
                    if 0 < rate < 30:
                        known = rate in SWISS_VAT_RATES
                        reason = "MWST-Zeile" + ("" if known else " (kein Schweizer Satz)")
                        confidence = 0.7 if known else 0.45
                        out.append(Suggestion("mwst_satz", _fmt_rate(rate), confidence, _snippet(candidate), reason))
                        break
        line_amounts = [a for a in amounts if a.line.index == line.index and a.value != total]
        if line_amounts and not any(s.field == "mwst_betrag" for s in out):
            amount = line_amounts[-1]
            if total is None or amount.value < total:
                out.append(Suggestion("mwst_betrag", _fmt_amount(amount.value), 0.5, _snippet(line), "MWST-Zeile"))
        if {s.field for s in out} >= {"mwst_satz", "mwst_betrag"}:
            break
    return out


# ------------------------------------------------------------------- date


def _make_date(year: int, month: int, day: int) -> date | None:
    if year < 100:
        year += 2000
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _suggest_date(lines: list[_Line], today: date) -> Suggestion | None:
    occurrences: list[tuple[date, _Line]] = []
    for line in lines:
        for m in _NUM_DATE_RE.finditer(line.text):
            d = _make_date(int(m[4]), int(m[3]), int(m[1]))
            if d:
                occurrences.append((d, line))
        for m in _ISO_DATE_RE.finditer(line.text):
            d = _make_date(int(m[1]), int(m[2]), int(m[3]))
            if d:
                occurrences.append((d, line))
        for m in _TEXT_DATE_RE.finditer(line.text):
            d = _make_date(int(m[3]), _MONTHS[m[2].lower()], int(m[1]))
            if d:
                occurrences.append((d, line))
    scored: dict[date, float] = {}
    counts: dict[date, int] = defaultdict(int)
    best_line: dict[date, _Line] = {}
    reasons: dict[date, str] = {}
    for d, line in occurrences:
        if not (today.year - 15 <= d.year <= today.year + 1):
            continue  # e.g. a serial number that happens to look like a date
        score = 1.0
        why = []
        if _DATE_WORD.search(line.text):
            score += 2.0
            why.append("Zeile mit 'Datum'")
        if _DUE_WORD.search(line.text):
            score -= 2.0
        if _TIME_RE.search(line.text):
            score += 0.5
            why.append("mit Uhrzeit")
        if (d - today).days > 1:
            score -= 1.5  # receipts are not issued in the future
        counts[d] += 1
        if d not in scored or score > scored[d]:
            scored[d], best_line[d], reasons[d] = score, line, ", ".join(why)
    if not scored:
        return None
    for d in scored:
        scored[d] += min(1.5, 0.5 * (counts[d] - 1))
    ranked = sorted(scored.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    best, score = ranked[0]
    parts = [reasons[best]] if reasons[best] else []
    if counts[best] > 1:
        parts.append(f"{counts[best]}× im Text")
    return Suggestion(
        "belegdatum",
        best.isoformat(),
        _confidence(score, 4.0),
        _snippet(best_line[best]),
        "; ".join(parts) or "einziges Datum",
        [(d.isoformat(), _confidence(s, 4.0)) for d, s in ranked[1:4]],
    )


# --------------------------------------------------------------- supplier


def _clean_name(name: str) -> str:
    name = name.strip(" ,;:-–|/*.")
    name = " ".join(name.split())
    if name.isupper() and len(name) > 4:
        # "COOP GENOSSENSCHAFT" -> "Coop Genossenschaft"; legal forms stay upper case.
        words = [w if w in ("AG", "SA", "KG", "SE") else w.capitalize() for w in name.split()]
        name = " ".join(words)
    return name


def _letters(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha())


def _suggest_supplier(lines: list[_Line]) -> Suggestion | None:
    # case-folded name -> (score, line, reason, display name)
    candidates: dict[str, tuple[float, _Line, str, str]] = {}

    def add(name: str, score: float, line: _Line, reason: str) -> None:
        name = _clean_name(name)
        if _letters(name) < 3:
            return
        key = name.casefold()
        if key not in candidates or score > candidates[key][0]:
            candidates[key] = (score, line, reason, name)

    uid_lines = set()
    # Company name in front of the UID number (the VAT-registered issuer).
    for line in lines:
        match = _UID_RE.search(line.text)
        if not match:
            continue
        uid_lines.add(line.index)
        # "MWST-Nr. CHE-…" / "UID: CHE-…": labels in front of the number are not a name.
        before = _UID_LABEL_RE.sub("", line.text[: match.start()])
        if _letters(before) >= 3:
            add(before, 0.7, line, "Firmenname vor der UID-Nummer")
            continue
        # UID on its own line: the nearest line above with a legal form (letterhead).
        for above in reversed(lines[max(0, line.index - 4) : line.index]):
            if _LEGAL_FORM_RE.search(above.text) and not _AMOUNT_RE.search(above.text):
                add(above.text, 0.65, above, "Firma über der UID-Nummer")
                break
    # Known retailers/brands.
    for brand in KNOWN_SUPPLIERS:
        pattern = re.compile(r"(?<![\w])" + re.escape(brand.casefold()) + r"(?![\w])")
        for line in lines:
            if not pattern.search(line.text.casefold()):
                continue
            if line.index in uid_lines:
                # Same company as the UID name: strengthen that candidate instead.
                for key, (score, cand_line, reason, display) in list(candidates.items()):
                    if cand_line.index == line.index and brand.casefold() in key:
                        candidates[key] = (min(0.9, score + 0.1), cand_line, reason + " (bekannter Anbieter)", display)
                continue
            add(brand, 0.8 if line.index < 8 else 0.6, line, "bekannter Anbieter")
            break
    # Web domains (www.digitec.ch -> Digitec).
    for line in lines:
        for match in _DOMAIN_RE.finditer(line.text):
            name = match.group(1).lower()
            if name in _IGNORED_DOMAINS:
                continue
            known = next((b for b in KNOWN_SUPPLIERS if b.casefold().replace(" ", "") == name), None)
            add(known or name.capitalize(), 0.6 if known else 0.5, line, "Webadresse")
    # Lines with a legal form near the top (letterhead of an invoice).
    for line in lines[:12]:
        if line.index in uid_lines or not _LEGAL_FORM_RE.search(line.text):
            continue
        if _letters(line.text) >= 4 and len(line.text) <= 60 and not _AMOUNT_RE.search(line.text):
            add(line.text, 0.6, line, "Zeile mit Rechtsform")
    # Last resort: the first wordy line at the top.
    for line in lines[:5]:
        text = line.text
        letters = _letters(text)
        if letters >= 4 and letters / max(1, len(text.replace(" ", ""))) >= 0.7 and not _HEADER_WORDS.match(text):
            add(text, 0.3, line, "erste Textzeile")
            break
    if not candidates:
        return None
    ranked = sorted(candidates.values(), key=lambda c: c[0], reverse=True)
    score, line, reason, display = ranked[0]
    return Suggestion(
        "lieferant",
        display,
        round(score, 2),
        _snippet(line),
        reason,
        [(d, round(s, 2)) for s, _, _, d in ranked[1:4]],
    )


# ------------------------------------------------------------------- main


def suggest_fields(text: str, today: date | None = None) -> Suggestions:
    """Suggestions for the archive fields from recognised text (may be partial or empty)."""
    today = today or date.today()
    lines = _lines(text or "")
    amounts = _amounts(lines)
    result = Suggestions()
    total, occurrence = _suggest_total(lines, amounts)
    if total is not None:
        result.fields["betrag"] = total
    result.fields["waehrung"] = _suggest_currency(lines, occurrence)
    for vat in _suggest_vat(lines, amounts, Decimal(total.value) if total else None):
        result.fields[vat.field] = vat
    d = _suggest_date(lines, today)
    if d is not None:
        result.fields["belegdatum"] = d
    supplier = _suggest_supplier(lines)
    if supplier is not None:
        result.fields["lieferant"] = supplier
    if not lines:
        result.fields.pop("waehrung", None)
    return result


# ------------------------------------------------------ known values (GUI)

# Words that say nothing about which supplier it is (legal forms, fillers).
_NAME_STOPWORDS = {
    "ag", "gmbh", "sa", "sarl", "sagl", "ltd", "inc", "kg", "co", "und", "the", "der", "die", "das",
    "genossenschaft", "cooperative", "filiale", "shop",
}  # fmt: skip
_NAME_TOKEN_RE = re.compile(r"[^\W_]+")


def _name_tokens(text: str) -> list[str]:
    import unicodedata

    folded = unicodedata.normalize("NFKD", text.casefold().replace("ß", "ss"))
    plain = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return _NAME_TOKEN_RE.findall(plain)


def rank_known_names(text: str, known: list[str], suggested: str | None = None) -> list[str]:
    """Previously used names (e.g. Lieferanten) that fit this receipt, best first.

    A known name fits if most of its significant words (>= 3 letters, no legal
    forms) occur in the recognised ``text`` (at least 60 %, i.e. both words of
    a two-word name or two of three, and at least one word with 4+ letters),
    or if it equals the OCR ``suggested`` value. Used by the GUI so that the user's own earlier spelling ranks above
    the raw OCR suggestion (``Muster Elektronik Zürich`` instead of the
    legal entity ``Muster Handel AG`` printed next to the UID).
    ``known`` is ordered by preference (e.g. frequency); ties keep that order.
    """
    text_words = set(_name_tokens(text or ""))
    suggested_key = " ".join(_name_tokens(suggested or ""))
    scored: list[tuple[float, int, str]] = []
    for order, name in enumerate(known):
        words = [w for w in _name_tokens(name) if len(w) >= 3 and w not in _NAME_STOPWORDS]
        if suggested_key and " ".join(_name_tokens(name)) == suggested_key:
            scored.append((2.0, order, name))
            continue
        if not words:
            continue
        found = [w for w in words if w in text_words]
        share = len(found) / len(words)
        if share >= 0.6 and any(len(w) >= 4 for w in found):
            scored.append((share, order, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [name for _, _, name in scored]
