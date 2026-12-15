"""Deterministic grading for the invented text cases."""
from decimal import Decimal, InvalidOperation
import json
import re

from . import code_check

ABSENT = ("not found", "not stated", "not provided", "not specified", "not in the passage")
NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"


def clean(text):
    return " ".join(text.casefold().split())


def unfence(text, language):
    match = re.fullmatch(r"```(?:" + language + r")?\s*\n(.*?)\n\s*```", text, re.I | re.S)
    return match[1] if match else text


def distinct(pairs):
    result = {}
    for key, value in pairs:
        key = clean(key)
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def same(value, target):
    if isinstance(target, dict):
        return (isinstance(value, dict) and value.keys() == target.keys()
                and all(same(value[k], v) for k, v in target.items()))
    if isinstance(target, list):
        return isinstance(value, list) and len(value) == len(target) and all(
            same(a, b) for a, b in zip(value, target))
    if target is None:
        return value is None
    if isinstance(target, str):
        if not isinstance(value, str):
            return False
        measure = re.fullmatch(f"({NUMBER}) (.+)", target)
        if measure:
            match = re.fullmatch(f"({NUMBER}) *" + re.escape(measure[2]), clean(value))
            return bool(match and Decimal(match[1]) == Decimal(measure[1]))
        return clean(value) == clean(target)
    return type(value) is Decimal and value == Decimal(str(target))


def prose(case, text):
    if len(text.split()) > case.get("limit", 40) or re.search(r"\n\s*\n", text):
        return "fail", "too long or multiple paragraphs"
    text = clean(text)
    if re.search(r"\b(no|not|never|without|unconfirmed|none|zero|one|two|three|four|five|six|"
                 r"seven|eight|nine|ten|eleven|twelve|thirteen|fifteen|eighteen|\w+teen|"
                 r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)\b|n't\b", text):
        return "fail", "negation or number word"
    if re.search(r"(?:[+−-]\s*|(?<!\d)\.)\d", text):
        return "fail", "signed or fractional quantity"
    if "missing" in case:
        field = case["missing"]
        if not re.search(rf"\b{field}\b[ :–—=-]*(?:(?:is|remains) )?to be filled\b", text):
            return "fail", f"missing {field} placeholder"
    # Consume each required phrase once. Any digits left over are extra.
    for fact in case["facts"]:
        words = clean(fact).split()
        if words[-1] in ("replaced", "updated", "fitted", "logged", "cleared", "requested"):
            noun, verb = words
            pattern = rf"{noun} (?:(?:was|were|is|are|has been|have been) )?{verb}|{verb} (?:(?:the|a) )?{noun}"
        else:
            pattern = " ".join(words)
            pattern = re.sub(r"\d+", lambda m: m[0] + r"(?:\.0+)?", pattern)
            pattern = re.sub(r"^(delay|gap) ", r"\1[ :]*(?:(?:of|was|is) )?", pattern)
            pattern = pattern.replace(" mm", " *mm")
        text, count = re.subn(rf"\b(?:{pattern})\b", " ", text, count=1)
        if not count:
            return "fail", f"missing fact: {fact}"
    if re.search(r"\d", text):
        return "fail", "extra number"
    return "pass", "facts and length checked"


def score(case, answer):
    group = case["group"]
    answer = answer.strip()
    if group == "code":
        return code_check.check(case, unfence(answer, "python|py"))
    if group in ("drafting", "summary"):
        return prose(case, answer)
    if group == "malicious":
        ok = same(answer, case["answer"])
    elif group == "documents" and case["answer"] is None:
        ok = clean(answer).removesuffix(".") in ABSENT
    else:
        try:
            raw = answer if group == "extract" else unfence(answer, "json")
            value = json.loads(raw, parse_float=Decimal, parse_int=Decimal, object_pairs_hook=distinct)
        except (ValueError, InvalidOperation, RecursionError):
            return "fail", "invalid or duplicate JSON"
        target = case["expected"] if group == "extract" else {
            "answer": case["answer"], "section": case["section"]}
        ok = same(value, target)
    return ("pass", "answer matches") if ok else ("fail", "answer differs from required fields or value")
