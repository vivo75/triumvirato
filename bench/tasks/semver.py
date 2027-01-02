import re

FUNC = "satisfies"
PROMPT = """Scrivi `satisfies(version: str, range: str) -> bool` per versioni semver 2.0.0 e un
sottoinsieme degli intervalli di npm.

Versione: `MAGGIORE.MINORE.PATCH[-prerelease][+build]` come in semver 2.0.0 (niente zeri iniziali
negli identificatori numerici; build ignorata; precedenza come nella specifica).
Intervallo: uno o più gruppi separati da `||`; un gruppo è uno o più comparatori separati da spazi,
tutti da soddisfare. Comparatore: `<`, `<=`, `>`, `>=`, `=`, `^`, `~` o niente (vale `=`), seguito
senza spazi da una versione completa.
- `^1.2.3` = `>=1.2.3` e `<2.0.0-0`; `^0.2.3` = fino a `<0.3.0-0`; `^0.0.3` = fino a `<0.0.4-0`.
- `~1.2.3` = `>=1.2.3` e `<1.3.0-0`.
- Una versione con prerelease soddisfa un gruppo solo se, oltre a rispettarne i comparatori, almeno
  un comparatore scritto nel gruppo ha una prerelease con la stessa terna MAGGIORE.MINORE.PATCH.

Errori (`ValueError`): versione o intervallo non validi, gruppo vuoto. Tutto l'intervallo va
validato, anche se un gruppo precedente è già soddisfatto."""

_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_NUM = r"(0|[1-9][0-9]*)"
_VER = re.compile(rf"{_NUM}\.{_NUM}\.{_NUM}(?:-({_ID}(?:\.{_ID})*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")


def _ver(s):
    m = _VER.fullmatch(s)
    if not m:
        raise ValueError(s)
    pre = m[4].split(".") if m[4] else []
    key = tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre)
    return (int(m[1]), int(m[2]), int(m[3])), key


def _order(v):
    base, pre = v
    return base, not pre, pre


def reference(version, range):
    v = _ver(version)
    groups = []
    for text in range.split("||"):
        comps = []
        for tok in text.split():
            op, rest = re.fullmatch(r"(<=|>=|<|>|=|\^|~)?(.*)", tok, re.S).groups()
            comps.append((op or "=", _ver(rest)))
        if not comps:
            raise ValueError("gruppo vuoto")
        groups.append(comps)

    def ok(op, c):
        a, b = _order(v), _order(c)
        if op in ("^", "~"):
            M, m, p = c[0]
            if op == "~" or (M == 0 and m):
                top = (M, m + 1, 0)
            elif M:
                top = (M + 1, 0, 0)
            else:
                top = (0, 0, p + 1)
            return a >= b and a < _order((top, ((0, 0, ""),)))
        return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "=": a == b}[op]

    return any(all(ok(*c) for c in g) and (not v[1] or any(c[1] and c[0] == v[0] for _, c in g))
               for g in groups)


EXAMPLES = [
    (("1.2.3", "^1.0.0"), True), (("2.0.0-alpha", "^1.0.0"), False),
    (("1.2.3-beta", ">1.0.0"), False), (("1.2.3-beta.2", ">=1.2.3-beta.1"), True),
    (("1.2.3-beta.11", ">1.2.3-beta.2"), True), (("1.0.0-alpha.1", "<1.0.0-alpha.beta"), True),
    (("0.0.4", "^0.0.3"), False), (("0.2.9", "^0.2.3"), True), (("1.3.0", "~1.2.3"), False),
    (("1.0.0+x", "1.0.0+y"), True), (("1.0.0", "<1.0.0 || >=1.0.0"), True),
    (("01.0.0", "1.0.0"), ValueError), (("1.0.0", "1.0.0 ||"), ValueError),
    (("1.0.0", "1.0.0 || bad"), ValueError), (("1.0.0", ">= 1.0.0"), ValueError),
    (("1.0.0-01", "1.0.0"), ValueError),
]


def cases(rnd):
    def ver():
        s = f"{rnd.randint(0, 2)}.{rnd.randint(0, 2)}.{rnd.randint(0, 3)}"
        if rnd.random() < .4:
            s += "-" + ".".join(rnd.choice(["alpha", "beta", "0", "2", "11", "x-1", "Z"])
                                for _ in range(rnd.randint(1, 3)))
        return s + rnd.choice(["", "", "+b.01"])

    def group():
        return " ".join(rnd.choice(["", "=", "<", "<=", ">", ">=", "^", "~"]) + ver()
                        for _ in range(rnd.choice([1, 1, 2])))

    out = [(ver(), " || ".join(group() for _ in range(rnd.choice([1, 1, 2])))) for _ in range(600)]
    for bad in ("1.2", "v1.2.3", "1.2.3-", "1.2.3-a..b", "1.2.3-00", "1.2.3+", ""):
        out += [(bad, "1.0.0"), ("1.0.0", bad)]
    return out
