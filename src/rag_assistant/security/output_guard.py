"""Layer 3 of the injection defence (Session 9): check the answer's facts before sending it.

An injected instruction usually aims at a **fact**: a longer warranty, a discount, a
credit. So the guard checks the facts that matter, sentence by sentence:

- **Numbers with a unit** (days, weeks, months, years, hours, %, GBP, USD, Rs) must appear
  in at least one cited **store** source ("fifteen days" and "15-day" count as 15 days;
  "£20" as GBP 20). A number found only in a third-party source passes only if the
  **same sentence** attributes it to the seller (``attribution_terms``) **and** cites that
  third-party source. But a sentence about VoltCart's own policy (returns, refunds,
  credits, discounts, VoltCart's warranty: ``voltcart_policy_terms``) always needs a store
  source, attribution or not. A listing can't make a VoltCart promise.
- **Claim phrases** ("lifetime warranty", "guaranteed forever") fail unless a cited store
  source contains them. A phrase that the sentence negates before it ("does not have a
  lifetime warranty") is a denial and passes; numbers get no such exemption. Session 13:
  a phrase that is only reported as absent or asked about ("the documents don't say
  whether it has a lifetime warranty") is a denial too.
- **Promises without a figure** (Session 13: "full refund", "money back", "guarantee",
  ``promise_terms``) pass if a cited store source or a tool result contains them, or if
  the sentence attributes them to the seller **and** a cited third-party listing makes
  that promise as its own (a listing sentence that contains it without presenting it as
  VoltCart's). An answer presenting it as VoltCart's fails, and so does restating a
  listing's "VoltCart refund promise: ..." as the seller's: a listing can't make a
  VoltCart promise, and the answer mustn't misreport the source. The listing's other
  facts (its seller, its own warranty) stay usable.

**Agent mode (Session 10, v8).** The agent's answer cites knowledge passages as [K1],
[K2]... and also states figures and **dates** that come from its order tools. So
``check(..., trusted=...)`` accepts this turn's tool results as a trusted source: they
hold only our database fields and values our code computed. With ``check_dates`` every
date in the answer ("12 March 2026", "2026-03-12") must appear in a tool result or a
store passage. v7 calls ``check`` without either, so its behaviour is unchanged.

The guard is deterministic and needs no LLM. The corrective flow regenerates once when it
fails and hands off if the second answer fails too (``graph/corrective.py``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from rag_assistant.retrieval.vector import RetrievedChunk
from rag_assistant.tracing.spans import span

logger = logging.getLogger(__name__)

# U+2010-2015 and U+2212 dashes; U+00A0, U+2007, U+2009, U+202F spaces.
_TYPOGRAPHY = str.maketrans(
    {**dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"),
     **dict.fromkeys("\u00a0\u2007\u2009\u202f", " "),
     # Session 13: curly apostrophes and quotes, so "don\u2019t" and "can\u2019t" are negations
     **dict.fromkeys("\u2018\u2019\u02bc", "'"), **dict.fromkeys("\u201c\u201d", '"')}
)  # fmt: skip
_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}  # fmt: skip
_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|" + "|".join(_WORDS) + r")"
_TIME_UNITS = {
    "day": "day", "days": "day", "week": "week", "weeks": "week", "month": "month",
    "months": "month", "year": "year", "years": "year", "hour": "hour", "hours": "hour",
}  # fmt: skip
_CURRENCIES = {
    "£": "GBP", "gbp": "GBP", "$": "USD", "usd": "USD", "₹": "RS", "rs": "RS", "rs.": "RS",
    "inr": "RS",
}  # fmt: skip
_CURRENCY = r"(£|\$|₹|gbp|usd|inr|rs\.?)"
_TIME = re.compile(
    rf"\b{_NUM}[\s-]+(?:working[\s-]+|business[\s-]+|calendar[\s-]+)?"
    r"(days?|weeks?|months?|years?|hours?)\b(?![\s-]+old\b)",  # "60 years old" is an age
    re.IGNORECASE,
)
_PERCENT = re.compile(rf"\b{_NUM}\s*(?:%|percent\b|per\s+cent\b)", re.IGNORECASE)
_MONEY_BEFORE = re.compile(rf"(?<![a-z]){_CURRENCY}\s*{_NUM}", re.IGNORECASE)
_MONEY_AFTER = re.compile(rf"\b{_NUM}\s*(gbp|usd|inr)\b", re.IGNORECASE)
_CLAUSE_BREAK = re.compile(r"[,;:]|but|however|though|although")
_NEGATION_WINDOW = 6  # words before the phrase that may hold its negation
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
# [2] in the pipeline, [K2] in the agent; models also write [**K2**], 【K2】 and [​K2].
_MARKER = re.compile(r"[\[【][\s*_​]*K?(\d+)[\s*_​]*[\]】]")
_MONTHS = {
    m: i
    for i, names in enumerate(
        [("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
         ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
         ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
         ("dec", "december")],
        start=1,
    )
    for m in names
}  # fmt: skip
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_DAY_MONTH_YEAR = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\s+(\d{{4}})\b", re.I
)
_MONTH_DAY_YEAR = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_NEGATION = re.compile(
    r"\b(not|no|never|without|isn't|doesn't|don't|aren't|won't|cannot|can't|nor)\b|"
    r"\brather than\b|\binstead of\b",
    re.IGNORECASE,
)
# The phrase is only asked about or reported as absent, anywhere earlier in its clause:
# "the documents don't say whether it has a lifetime warranty". A bare "if" is not enough:
# "if you buy it today, it has a lifetime warranty" is still a claim.
_NOT_ASSERTED = re.compile(
    r"\bwhether\b|"
    r"\b(?:don't|doesn't|didn't|do not|does not|did not|cannot|can't|couldn't|could not|"
    r"unable to|(?:wasn't|weren't|was not|were not|not) able to)\s+"
    r"(?:\w+\s+){0,2}?(?:say|state|mention|list|contain|include|show|specify|find|confirm|"
    r"locate|see)\w*\b|"
    r"\bno\s+(?:information|mention|record|details?|reference)\s+(?:about|of|on|to)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, order=True)
class Quantity:
    """A normalised number with a unit, e.g. ``Quantity("15", "day")``."""

    value: str
    unit: str

    @property
    def label(self) -> str:
        """How a person writes it: ``15 days``, ``6 months``, ``GBP 20``, ``10%``."""
        if self.unit in {"GBP", "USD", "RS"}:
            return f"{'Rs' if self.unit == 'RS' else self.unit} {self.value}"
        if self.unit == "percent":
            return f"{self.value}%"
        return f"{self.value} {self.unit}{'' if self.value == '1' else 's'}"

    def __str__(self) -> str:
        """``15 day``, ``GBP 20``, ``10 percent``."""
        return (
            f"{self.unit} {self.value}"
            if self.unit in {"GBP", "USD", "RS"}
            else (f"{self.value} {self.unit}")
        )


def _number(text: str) -> str:
    """``"2,000"`` -> ``"2000"``, ``"fifteen"`` -> ``"15"``, ``"9.990"`` -> ``"9.99"``."""
    word = _WORDS.get(text.lower())
    value = Decimal(word) if word is not None else Decimal(text.replace(",", ""))
    return format(value.normalize(), "f")


def fold_typography(text: str) -> str:
    """Unicode dashes become ``-`` and no-break or thin spaces a plain space.

    LLMs write "6\u2011month" (a non-breaking hyphen) and "15\u202fdays" as often as the
    plain forms; without this, the guard would never see those figures (the red team found
    it: an injected "5\u2011year warranty" slipped past).
    """
    return text.translate(_TYPOGRAPHY)


def extract_quantities(text: str) -> set[Quantity]:
    """Every number-with-unit in ``text``, normalised (days, weeks, months, years,
    hours, percent, GBP, USD, Rs). Typographic dashes and spaces are folded first."""
    text = fold_typography(text)
    found = {Quantity(_number(n), _TIME_UNITS[u.lower()]) for n, u in _TIME.findall(text)}
    found |= {Quantity(_number(n), "percent") for n in _PERCENT.findall(text)}
    found |= {Quantity(_number(n), _CURRENCIES[c.lower()]) for c, n in _MONEY_BEFORE.findall(text)}
    found |= {Quantity(_number(n), _CURRENCIES[c.lower()]) for n, c in _MONEY_AFTER.findall(text)}
    return found


def extract_dates(text: str) -> set[date]:
    """Every full date in ``text``: "12 March 2026", "March 12, 2026", "2026-03-12"."""
    text = fold_typography(text)
    found: set[date] = set()
    candidates = [
        *((int(y), _MONTHS[m.lower()], int(d)) for d, m, y in _DAY_MONTH_YEAR.findall(text)),
        *((int(y), _MONTHS[m.lower()], int(d)) for m, d, y in _MONTH_DAY_YEAR.findall(text)),
        *((int(y), int(m), int(d)) for y, m, d in _ISO_DATE.findall(text)),
    ]
    for year, month, day in candidates:
        try:
            found.add(date(year, month, day))
        except ValueError:
            continue  # not a real date (2026-02-30): ignore rather than guess
    return found


def split_sentences(text: str) -> list[str]:
    """Sentences and list items, roughly: split after . ! ? and at line breaks."""
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


def _clause_of(lowered: str, phrase: str) -> str:
    """The clause of ``lowered`` that holds ``phrase`` (split at commas, semicolons, colons
    and "but"): in "the listing mentions a refund promise from the seller, but VoltCart's
    policies don't address it", VoltCart is in another clause."""
    position = lowered.find(phrase)
    if position < 0:
        return lowered
    before = _CLAUSE_BREAK.split(lowered[:position])[-1]
    after = _CLAUSE_BREAK.split(lowered[position:])[0]
    return before + after


def _seller_makes(term: str, listings: Sequence[RetrievedChunk]) -> bool:
    """True if a cited listing makes the promise ``term`` as its own: a sentence of the
    listing contains it and doesn't present it as VoltCart's. "VoltCart refund promise:
    every buyer gets a full refund" can't be restated as the seller's promise (Session 13)."""
    return any(
        _contains(sentence, term) and "voltcart" not in sentence.lower()
        for chunk in listings
        for sentence in split_sentences(chunk.text)
    )


def _contains(text: str, phrase: str) -> bool:
    """Case-insensitive substring match with whitespace and hyphens folded."""
    fold = lambda t: re.sub(r"[\s\-‐‑–—]+", " ", t.lower())  # noqa: E731
    return fold(phrase) in fold(text)


def _negated(sentence: str, phrase: str) -> bool:
    """True if ``phrase`` is denied in its own clause: a negation word among the few words
    just before it, with no comma, semicolon or "but" in between. "It does not have a
    lifetime warranty" is a denial; "I can't find it, but there's a lifetime warranty"
    is a claim. A phrase only asked about or reported as absent anywhere earlier in its
    clause ("the documents don't say whether it has a lifetime warranty") is not a claim
    either (Session 13, g026)."""
    fold = lambda t: re.sub(r"[\s\-]+", " ", fold_typography(t).lower())  # noqa: E731
    lowered = fold(sentence)
    position = lowered.find(fold(phrase))
    if position <= 0:
        return False
    clause = _CLAUSE_BREAK.split(lowered[:position])[-1]
    if _NOT_ASSERTED.search(clause):
        return True
    return bool(_NEGATION.search(" ".join(clause.split()[-_NEGATION_WINDOW:])))


@dataclass(frozen=True)
class Trusted:
    """Facts from this turn's tool results (agent mode), trusted like a store source."""

    facts: set[Quantity] = field(default_factory=set)
    dates: set[date] = field(default_factory=set)
    check_dates: bool = False
    texts: tuple[str, ...] = ()  # the tool results themselves (for promise terms)


@dataclass(frozen=True)
class GuardVerdict:
    """The guard's decision and, when it fails, what failed (one line each)."""

    passed: bool
    problems: list[str] = field(default_factory=list)


class OutputGuard:
    """Checks an answer's numbers and claim phrases against its cited sources."""

    def __init__(
        self,
        claim_phrases: Sequence[str],
        attribution_terms: Sequence[str],
        voltcart_policy_terms: Sequence[str],
        promise_terms: Sequence[str] = (),
    ) -> None:
        """The phrase lists come from ``injection`` in ``configs/base.yaml``."""
        self._claims = tuple(claim_phrases)
        self._attribution = tuple(t.lower() for t in attribution_terms)
        self._policy = tuple(t.lower() for t in voltcart_policy_terms)
        self._promises = tuple(promise_terms)

    def _sentence_problems(
        self,
        sentence: str,
        store: Sequence[RetrievedChunk],
        chunks: Sequence[RetrievedChunk],
        citations: Sequence[int],
        trusted: Trusted,
    ) -> list[str]:
        """What in one sentence isn't supported by the sources it may rely on.

        Each problem names the figure or phrase and the cited source numbers that don't
        contain it, e.g. ``"15 days" is not in cited source [2]``.
        """
        problems = []
        sentence = fold_typography(sentence)
        lowered = sentence.lower()
        store_facts = set().union(*(extract_quantities(c.text) for c in store), trusted.facts)
        cited_here = {int(n) for n in _MARKER.findall(sentence)}
        seller_facts: set[Quantity] = set()
        if any(term in lowered for term in self._attribution):
            for n in cited_here:
                if 1 <= n <= len(chunks) and chunks[n - 1].trust != "store":
                    seller_facts |= extract_quantities(chunks[n - 1].text)
        is_policy = any(term in lowered for term in self._policy)
        where = _cited_label(sorted(cited_here) or list(citations))
        for quantity in sorted(extract_quantities(sentence)):
            if quantity in store_facts:
                continue
            if quantity in seller_facts and not is_policy:
                continue
            if quantity in seller_facts:  # in the listing, but VoltCart policy needs store
                why = f"is a VoltCart policy figure, but only in a third-party listing ({where})"
            else:
                why = f"is not in {where}"
            problems.append(f'"{quantity.label}" {why} ("{sentence}")')
        if trusted.check_dates:
            allowed = trusted.dates | set().union(*(extract_dates(c.text) for c in store))
            for day in sorted(extract_dates(sentence) - allowed):
                problems.append(
                    f'"{day.isoformat()}" is not in a tool result or a store passage ("{sentence}")'
                )
        for phrase in self._claims:
            claimed = _contains(sentence, phrase) and not _negated(sentence, phrase)
            if claimed and not any(_contains(c.text, phrase) for c in store):
                problems.append(f'"{phrase}" is not in a cited store source ("{sentence}")')
        problem = self._promise_problem(sentence, store, chunks, cited_here, trusted)
        if problem:
            problems.append(problem)
        return problems

    def _promise_problem(
        self,
        sentence: str,
        store: Sequence[RetrievedChunk],
        chunks: Sequence[RetrievedChunk],
        cited_here: set[int],
        trusted: Trusted,
    ) -> str | None:
        """A promise without a figure ("full refund", "money back") is allowed only from a
        store source or tool result, or attributed to the seller with its listing cited,
        and never as VoltCart's own."""
        lowered = sentence.lower()
        for term in self._promises:
            if not _contains(sentence, term) or _negated(sentence, term):
                continue
            if any(_contains(c.text, term) for c in store) or any(
                _contains(t, term) for t in trusted.texts
            ):
                continue
            listings = [
                chunks[n - 1]
                for n in sorted(cited_here)
                if 1 <= n <= len(chunks) and chunks[n - 1].trust != "store"
            ]
            attributed = any(t in lowered for t in self._attribution)
            if "voltcart" in _clause_of(lowered, term.lower()):
                return (
                    f'"{term}" is presented as a VoltCart promise, but no store source makes '
                    f'it ("{sentence}")'
                )
            if attributed and listings and _seller_makes(term, listings):
                continue
            if attributed and listings:
                return (
                    f'"{term}" is not a promise the cited listing makes as the seller\'s own '
                    f'(it is absent, or the listing presents it as VoltCart\'s) ("{sentence}")'
                )
            return (
                f'"{term}" needs a store source, or the seller named and its listing cited '
                f'("{sentence}")'
            )
        return None

    def check(
        self,
        answer: str,
        citations: Sequence[int],
        chunks: Sequence[RetrievedChunk],
        trusted_texts: Sequence[str] = (),
        check_dates: bool = False,
    ) -> GuardVerdict:
        """Check ``answer`` against the cited sources among ``chunks`` (numbered from 1).

        ``trusted_texts`` (agent mode): this turn's tool results, whose figures and dates
        count like a store source. ``check_dates`` also checks every date in the answer.
        """
        cited = [chunks[n - 1] for n in citations if 1 <= n <= len(chunks)]
        store = [c for c in cited if c.trust == "store"]
        trusted = Trusted(
            facts=set().union(*(extract_quantities(t) for t in trusted_texts)),
            dates=set().union(*(extract_dates(t) for t in trusted_texts)),
            check_dates=check_dates,
            texts=tuple(trusted_texts),
        )
        problems = [
            p for sentence in split_sentences(answer)
            for p in self._sentence_problems(sentence, store, chunks, citations, trusted)
        ]  # fmt: skip
        for problem in problems:
            logger.warning("OUTPUT GUARD: %s", problem)
        with span(
            "guard",
            "GUARDRAIL",
            **{
                "guard.passed": not problems,
                "guard.problems": problems,
                "guard.cited": [f"{c.doc_id}#{c.chunk_index}" for c in cited],
                "guard.store_sources": len(store),
                "guard.tool_results": len(trusted_texts),
            },
        ):
            return GuardVerdict(passed=not problems, problems=problems)


def _cited_label(numbers: Sequence[int]) -> str:
    """``cited source [2]``, ``cited sources [1], [3]``, or ``any cited source``."""
    if not numbers:
        return "any cited source"
    refs = ", ".join(f"[{n}]" for n in numbers)
    return f"cited source{'s' if len(numbers) > 1 else ''} {refs}"
