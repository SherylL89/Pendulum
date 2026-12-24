"""Turns a drafted report into text whose numbers come from tool results.

The author, a model or a rule, never writes a figure. It writes a reference such as
{{c1.r2.share_pct}} (tool call, row, field), and the value is read from the stored result here.
Any other figure is reported back as a problem, and marked unverified if it stays."""

import re
from datetime import date

from pydantic import BaseModel, Field

REFERENCE = re.compile(r"\{\{\s*(c\d+)\.(\w+)\.(\w+)\s*(\|\s*abs)?\s*\}\}")
BRACES = re.compile(r"\{\{.*?\}\}|\{\{|\}\}")
GARMENT_TERMS = re.compile(
    r"\b(?:double-(?:breasted|faced|knit|layer(?:ed)?|sided|strap)|(?:two|three|four)-(?:piece|tone|way|ply)"
    r"|half-(?:zip|sleeve|placket)|three-quarter(?=[ -](?:length|sleeve)))\b", re.I)
_ONES = "two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen"
_TENS = "(?:twen|thir|for|fif|six|seven|eigh|nine)ty"
FIGURE = re.compile(
    rf"[$€£¥]?\d(?:[\d,.]*\d)?(?:\s?%|x\b)?|[½¼¾⅓⅔]"
    rf"|\b(?:(?:{_TENS})(?:-\w+)?|{_ONES}|(?:one|a)[ -](?:third|quarter)|quarters|thirds"
    r"|hundreds?|thousands?|millions?|dozens?|half|halved|halving|doubl(?:e|ed|es|ing)|tripl(?:e|ed|es|ing)"
    r"|twice|(?:two|three|four|five|ten)fold)\b", re.I)
UP = r"up|rose|rise[ns]?|rising|increas\w+|gain\w*|grew|grow\w*|climb\w*|higher|added|adding|expand\w*"
DOWN = r"down|fell|fall\w*|drop\w*|decreas\w+|declin\w+|shr[aiu]nk\w*|lower\w*|lost|losing|cut|cuts|reduc\w+"
DIRECTION = re.compile(rf"\b(?:(?P<up>{UP})|(?P<down>{DOWN}))\b", re.I)

SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}
MONEY = {"average_price", "average_price_change", "typical_average_price", "first_price", "last_price", "price_change",
         "lowest_price"}
MAX_STRING = 200


class Claim(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    citations: list[str] = Field(default=[], max_length=20, description="IDs of the tool calls it rests on, e.g. c1")


class Section(BaseModel):
    heading: str = Field(min_length=1, max_length=120)
    claims: list[Claim] = Field(min_length=1, max_length=8)


class Draft(BaseModel):
    """Submit the finished report."""
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=1200, description="Two or three sentences")
    sections: list[Section] = Field(min_length=1, max_length=6)


class BadReference(Exception):
    pass


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}, {d.year}"


def format_value(field: str, row: dict, absolute: bool = False) -> str:
    if field == "id" or field.endswith("_id"):
        raise BadReference("is an internal ID, not a figure to show")
    if field == "snippet":
        raise BadReference("is quoted text; describe it in words")
    if field not in row:
        raise BadReference("does not exist in that row")
    value = row[field]
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str):
        if len(value) > MAX_STRING:
            raise BadReference("is too long to show")
        return _day(value) if field.endswith("_on") else value.replace("**", "")
    sign = "-" if value < 0 else "+" if value > 0 and "change" in field else ""
    if absolute:
        sign = ""
    size = abs(value)
    if field.endswith("_points"):
        return f"{sign}{size:.1f} points"
    plain = f"{size:,.2f}".rstrip("0").rstrip(".")
    if field.endswith("_pct"):
        return f"{sign}{plain}%"
    if field in MONEY:
        code = row.get("currency")
        if code is None:
            return f"{sign}{size:,.2f} (currency not known)"
        return f"{sign}{SYMBOLS.get(code, code + ' ')}{size:,.2f}"
    return sign + plain


class Renderer:
    """Checks texts against tool calls. `problems` collects what the author should correct."""

    def __init__(self, calls: list[dict]):
        self.calls = {c["id"]: c for c in calls if "error" not in c}
        self.problems: list[str] = []
        self.unverified = 0

    def _value(self, match, before: str) -> str:
        call_id, row_id, field, absolute = match.groups()
        if call_id not in self.calls:
            raise BadReference("names a tool call that does not exist or failed")
        row = next((r for r in self.calls[call_id]["rows"] if r["id"] == row_id), None)
        if row is None:
            raise BadReference("names a row that does not exist")
        shown = format_value(field, row, bool(absolute))
        if absolute and isinstance(row[field], (int, float)) and "change" in field:
            words = list(DIRECTION.finditer(before[-60:]))
            if words and row[field] and (words[-1]["up"] is not None) != (row[field] > 0):
                raise BadReference(f"is {row[field]}, which contradicts “{words[-1][0]}”")
        return shown

    def _flag(self, text: str) -> dict:
        self.unverified += 1
        return {"text": text, "unverified": True}

    def _words(self, text: str) -> list[dict]:
        """Text between references: any figure in it is unverified."""
        exempt = [m.span() for m in GARMENT_TERMS.finditer(text)]
        out, at = [], 0
        for m in FIGURE.finditer(text):
            if any(start <= m.start() < end for start, end in exempt):
                continue
            self.problems.append(f"“{m[0]}” in “{text.strip()[:80]}” is not a reference to a tool result")
            out += [{"text": text[at:m.start()]}, self._flag(m[0])]
            at = m.end()
        return [s for s in [*out, {"text": text[at:]}] if s["text"]]

    def segments(self, text: str) -> list[dict]:
        out, at = [], 0
        for braces in BRACES.finditer(text):
            out += self._words(text[at:braces.start()])
            at = braces.end()
            match = REFERENCE.fullmatch(braces[0])
            try:
                if match is None:
                    raise BadReference("is not of the form {{c1.r1.field}}")
                out.append({"text": self._value(match, text[:braces.start()]), "ref": ".".join(match.groups()[:3])})
            except BadReference as e:
                self.problems.append(f"{braces[0]} {e}")
                out.append(self._flag("figure unavailable"))
        return out + self._words(text[at:])

    def claim(self, claim: Claim) -> dict:
        segments = self.segments(claim.text)
        cited = [c for c in claim.citations if c in self.calls]
        if wrong := [c for c in claim.citations if c not in self.calls]:
            self.problems.append(f"citations {wrong} name tool calls that do not exist or failed")
        cited += [s["ref"].split(".")[0] for s in segments if "ref" in s]
        citations = sorted(set(cited), key=lambda c: int(c[1:]))
        if not citations:
            self.problems.append(f"“{claim.text[:80]}” cites no tool call")
            self.unverified += 1
        return {"segments": segments, "citations": citations, "unverified": not citations}


def render(draft: Draft, calls: list[dict]) -> tuple[dict, list[str]]:
    """The report as stored, and the problems found in it."""
    r = Renderer(calls)
    content = {
        "title": r.segments(draft.title), "summary": r.segments(draft.summary),
        "sections": [{"heading": r.segments(s.heading), "claims": [r.claim(c) for c in s.claims]}
                     for s in draft.sections],
    }
    return {**content, "unverified": r.unverified}, r.problems
