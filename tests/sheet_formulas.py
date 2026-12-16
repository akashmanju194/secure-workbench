"""Works out the few Excel functions the workbook uses, so tests can check its live formulas. Used by tests only."""

import re
from datetime import date, datetime

TOKEN = re.compile(r'\s*("[^"]*"|\$?[A-Z]{1,2}\$?\d+(?::\$?[A-Z]{1,2}\$?\d+)?|[A-Z]+(?=\()|\d+\.?\d*|<=|>=|<>|[-+*/(),=<>])')
COMPARE = {"=": lambda a, b: a == b, "<": lambda a, b: a < b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}


def ordered(value):
    """Excel counts an empty cell as zero, and any text as larger than any number."""
    return (1, value) if isinstance(value, str) else (0, value or 0)


class Sheet:
    def __init__(self, sheet):
        self.sheet = sheet

    def value(self, name):
        found = self.sheet[name].value
        if isinstance(found, (date, datetime)):
            return (found.date() if isinstance(found, datetime) else found).toordinal()
        if isinstance(found, str) and self.sheet[name].data_type == "f":
            self_tokens = getattr(self, "tokens", None)
            self.tokens = TOKEN.findall(found[1:])
            assert "".join(self.tokens) == re.sub(r'\s(?=(?:[^"]*"[^"]*")*[^"]*$)', "", found[1:]), found
            result = self.compare(True)
            assert not self.tokens, found
            self.tokens = self_tokens
            return result
        return found

    def take(self, wanted=None):
        token = self.tokens.pop(0)
        assert wanted in (None, token), (wanted, token)
        return token

    def next(self):
        return self.tokens[0] if self.tokens else None

    def compare(self, live):
        left = self.plus(live)
        if self.next() in COMPARE:
            test = COMPARE[self.take()]
            right = self.plus(live)
            return test(ordered(left), ordered(right)) if live else None
        return left

    def plus(self, live):
        left = self.times(live)
        while self.next() in ("+", "-"):
            sign, right = self.take(), self.times(live)
            left = (left + right if sign == "+" else left - right) if live else None
        return left

    def times(self, live):
        left = self.one(live)
        while self.next() in ("*", "/"):
            sign, right = self.take(), self.one(live)
            left = (left * right if sign == "*" else left / right) if live else None
        return left

    def one(self, live):
        token = self.take()
        if token == "(":
            value = self.compare(live)
            self.take(")")
            return value
        if token == "-":
            return -self.one(live) if live else self.one(live)
        if token[0] == '"':
            return token[1:-1]
        if token[0].isdigit():
            return float(token)
        if self.next() == "(":
            return self.function(token, live)
        if ":" in token:
            return [self.value(c.coordinate) for line in self.sheet[token.replace("$", "")] for c in line] if live else []
        return self.value(token.replace("$", "")) if live else None

    def function(self, name, live):
        self.take("(")
        values = []
        while True:
            # Only the branch of an IF that is chosen is worked out, as in Excel.
            on = live and (name != "IF" or not values or bool(values[0]) == (len(values) == 1))
            values.append(self.compare(on))
            if self.take() == ")":
                break
        if not live:
            return None
        if name == "IF":
            return values[1] if values[0] else values[2]
        flat = [v for value in values for v in (value if isinstance(value, list) else [value])]
        numbers = [v for v in flat if isinstance(v, (int, float)) and not isinstance(v, bool)]
        return {"AND": lambda: all(flat), "OR": lambda: any(flat), "NOT": lambda: not flat[0], "COUNT": lambda: len(numbers),
                "MAX": lambda: max(numbers), "ISNUMBER": lambda: bool(numbers)}[name]()
