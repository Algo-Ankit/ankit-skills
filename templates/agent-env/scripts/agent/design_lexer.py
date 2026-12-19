from __future__ import annotations

import re
from dataclasses import dataclass, field

JS_LANGS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}
JSX_LANGS = {".js", ".jsx", ".tsx", ".mjs", ".cjs"}
CHAR_QUOTE_LANGS = {".go", ".rs", ".java", ".kt", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".cs",
                    ".scala", ".swift"}
WORD = re.compile(r"[A-Za-z_$][\w$]*")
CHAR = re.compile(r"'(?:\\.|[^\\'\n])'")
EXPRESSION_START = set("(,=:[!&|?{};+-*%<>~^")
EXPRESSION_WORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield",
                    "await", "instanceof"}


class Unterminated(ValueError):
    pass


@dataclass
class Mode:
    kind: str
    depth: int = 0
    closing: bool = False
    start: int = 0
    plain: bool = True


@dataclass
class Lexed:
    text: str
    strings: list[tuple[int, int]] = field(default_factory=list)


class Lexer:
    def __init__(self, source: str, suffix: str) -> None:
        self.src = source
        self.n = len(source)
        self.out = list(source)
        self.i = 0
        self.js = suffix in JS_LANGS
        self.jsx = suffix in JSX_LANGS
        self.chars = suffix in CHAR_QUOTE_LANGS
        self.raw_backtick = suffix == ".go"
        self.last = ""
        self.dead: dict[str, int] = {}
        self.modes = [Mode("code")]
        self.strings: list[tuple[int, int]] = []

    def run(self) -> Lexed:
        steps = {"code": self.code, "template": self.template, "tag": self.tag, "children": self.children}
        while self.i < self.n:
            steps[self.modes[-1].kind]()
        if len(self.modes) > 1:
            raise Unterminated(f"a {self.modes[-1].kind} opened in this file never closes")
        return Lexed("".join(self.out), self.strings)

    def blank(self, start: int, end: int) -> None:
        for j in range(start, min(end, self.n)):
            if self.out[j] != "\n":
                self.out[j] = " "

    def peek(self, k: int = 1) -> str:
        return self.src[self.i + k] if self.i + k < self.n else ""

    def code(self) -> None:
        c = self.src[self.i]
        word = WORD.match(self.src, self.i) if c.isalpha() or c in "_$" else None
        if word:
            self.last = word.group(0)
            self.i = word.end()
        elif c.isspace():
            self.i += 1
        elif not self.literal(c):
            self.punctuation(c)

    def literal(self, c: str) -> bool:
        if self.src[self.i:self.i + 2] in ("//", "/*"):
            self.comment(self.src[self.i:self.i + 2])
            return True
        handler = {'"': self.double, "'": self.single, "`": self.tick, "/": self.slash, "<": self.angle}.get(c)
        return handler() if handler else False

    def double(self) -> bool:
        return self.line_string('"')

    def single(self) -> bool:
        return self.char_literal() if self.chars else self.line_string("'")

    def tick(self) -> bool:
        if not (self.js or self.raw_backtick):
            return False
        self.backtick()
        return True

    def slash(self) -> bool:
        return self.js and self.expression_start() and self.regex()

    def angle(self) -> bool:
        if not (self.jsx and self.expression_start() and (self.peek().isalpha() or self.peek() == ">")):
            return False
        self.blank(self.i, self.i + 1)
        self.modes.append(Mode("tag"))
        self.i += 1
        return True

    def expression_start(self) -> bool:
        return self.last == "" or self.last in EXPRESSION_START or self.last in EXPRESSION_WORDS

    def comment(self, two: str) -> None:
        end = self.src.find("\n", self.i) if two == "//" else self.src.find("*/", self.i + 2)
        if end < 0 and two == "/*":
            raise Unterminated("a block comment never closes")
        end = self.n if end < 0 else end + (2 if two == "/*" else 0)
        self.blank(self.i, end)
        self.i = end

    def line_end(self) -> int:
        end = self.src.find("\n", self.i)
        return self.n if end < 0 else end

    def line_string(self, quote: str) -> bool:
        if self.dead.get(quote, -1) > self.i:
            return False
        j = self.i + 1
        stop = self.line_end()
        while j < stop and self.src[j] != quote:
            j += 2 if self.src[j] == "\\" else 1
        if j >= stop:
            self.dead[quote] = stop
            return False
        self.close_literal(j + 1)
        return True

    def close_literal(self, end: int) -> None:
        self.strings.append((self.i, end))
        self.blank(self.i, end)
        self.i = end
        self.last = "a"

    def char_literal(self) -> bool:
        match = CHAR.match(self.src, self.i)
        if not match:
            return False
        self.close_literal(match.end())
        return True

    def backtick(self) -> None:
        if self.raw_backtick:
            end = self.src.find("`", self.i + 1)
            if end < 0:
                raise Unterminated("a raw string never closes")
            self.close_literal(end + 1)
            return
        self.blank(self.i, self.i + 1)
        self.modes.append(Mode("template", start=self.i))
        self.i += 1

    def regex_end(self, stop: int) -> int:
        j, in_class = self.i + 1, False
        while j < stop and (in_class or self.src[j] != "/"):
            ch = self.src[j]
            in_class = (in_class and ch != "]") or (not in_class and ch == "[")
            j += 2 if ch == "\\" else 1
        return j

    def regex(self) -> bool:
        stop = self.line_end()
        j = self.regex_end(stop) if self.dead.get("/", -1) <= self.i else stop
        if j >= stop:
            self.dead["/"] = stop
            return False
        flags = WORD.match(self.src, j + 1)
        end = flags.end() if flags else j + 1
        self.blank(self.i, end)
        self.i = end
        self.last = "a"
        return True

    def punctuation(self, c: str) -> None:
        mode = self.modes[-1]
        if c == "{":
            mode.depth += 1
        elif c == "}" and mode.depth == 0 and len(self.modes) > 1:
            self.blank(self.i, self.i + 1)
            self.modes.pop()
            self.i += 1
            return
        elif c == "}":
            mode.depth = max(mode.depth - 1, 0)
        self.last = c
        self.i += 1

    def template(self) -> None:
        c = self.src[self.i]
        if c == "\\":
            self.blank(self.i, self.i + 2)
            self.i += 2
        elif c == "`":
            self.blank(self.i, self.i + 1)
            done = self.modes.pop()
            self.i += 1
            self.last = "a"
            if done.plain:
                self.strings.append((done.start, self.i))
        elif c == "$" and self.peek() == "{":
            self.modes[-1].plain = False
            self.blank(self.i, self.i + 2)
            self.modes.append(Mode("code"))
            self.last = "("
            self.i += 2
        else:
            self.blank(self.i, self.i + 1)
            self.i += 1

    def tag(self) -> None:
        c = self.src[self.i]
        if c in "\"'":
            end = self.src.find(c, self.i + 1)
            if end < 0:
                raise Unterminated("a JSX attribute string never closes")
            self.blank(self.i, end + 1)
            self.i = end + 1
        elif c == "{":
            self.open_expression()
        elif c == "/" and self.peek() == ">":
            self.end_tag(self_closing=True)
        elif c == ">":
            self.end_tag(self_closing=False)
        else:
            self.blank(self.i, self.i + 1)
            self.i += 1

    def open_expression(self) -> None:
        self.blank(self.i, self.i + 1)
        self.modes.append(Mode("code"))
        self.last = "("
        self.i += 1

    def end_tag(self, self_closing: bool) -> None:
        width = 2 if self_closing else 1
        self.blank(self.i, self.i + width)
        self.i += width
        closing = self.modes.pop().closing
        if closing:
            self.modes.pop()
        elif not self_closing:
            self.modes.append(Mode("children"))
        if self.modes[-1].kind == "code":
            self.last = "a"

    def children(self) -> None:
        c = self.src[self.i]
        if c == "{":
            self.open_expression()
            return
        if c == "<" and self.peek() == "/":
            self.blank(self.i, self.i + 2)
            self.modes.append(Mode("tag", closing=True))
            self.i += 2
            return
        if c == "<" and (self.peek().isalpha() or self.peek() == ">"):
            self.modes.append(Mode("tag"))
        self.blank(self.i, self.i + 1)
        self.i += 1


def lex(source: str, suffix: str) -> Lexed:
    return Lexer(source, suffix).run()
