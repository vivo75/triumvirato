import re

FUNC = "subtract"
PROMPT = """Scrivi `subtract(a: str, b: str) -> str`: la differenza A meno B tra due insiemi di numeri
reali scritti come unioni di intervalli, per esempio "[1,3) (4,6]".

Ogni intervallo è `[` o `(`, un intero (anche negativo), `,`, un intero, `]` o `)`, senza spazi
interni; gli intervalli sono separati da uno o più spazi, in qualunque ordine, anche sovrapposti.
"[2,2]" è un punto; "(2,2)", "[2,2)", "(2,2]" sono vuoti. La stringa vuota è l'insieme vuoto.

Risultato in forma canonica: intervalli disgiunti, crescenti, separati da un solo spazio, uniti
ogni volta che la loro unione è un intervallo ("[1,2) [2,3]" diventa "[1,3]"; "[1,2) (2,3]" resta
così). Insieme vuoto: "".

Errori (`ValueError`): formato non valido, o estremo sinistro maggiore del destro. Gli estremi
possono essere interi molto grandi (10**18): il costo non deve dipendere dal loro valore."""


def _parse(s):
    out = []
    for tok in s.split(" "):
        if not tok:
            continue
        m = re.fullmatch(r"([\[(])(-?[0-9]+),(-?[0-9]+)([\])])", tok)
        if not m:
            raise ValueError(tok)
        lo, hi = int(m[2]), int(m[3])
        if lo > hi:
            raise ValueError(tok)
        # un taglio è (x, 0) = subito prima di x, (x, 1) = subito dopo
        start, end = (lo, int(m[1] == "(")), (hi, int(m[4] == "]"))
        if start < end:
            out.append((start, end))
    return out


def reference(a, b):
    A, B = _parse(a), _parse(b)
    cuts = sorted({c for s, e in A + B for c in (s, e)})
    merged = []
    for s, e in zip(cuts, cuts[1:]):
        if any(x <= s and e <= y for x, y in A) and not any(x <= s and e <= y for x, y in B):
            if merged and merged[-1][1] == s:
                merged[-1][1] = e
            else:
                merged.append([s, e])
    return " ".join(f"{'(' if s[1] else '['}{s[0]},{e[0]}{']' if e[1] else ')'}" for s, e in merged)


EXAMPLES = [
    (("[1,2) [2,3]", ""), "[1,3]"), (("[1,2) (2,3]", ""), "[1,2) (2,3]"),
    (("[1,5]", "[2,3]"), "[1,2) (3,5]"), (("[1,5]", "(2,3)"), "[1,2] [3,5]"),
    (("[1,5]", "[3,3]"), "[1,3) (3,5]"), (("[2,2]", "(2,2)"), "[2,2]"), (("(2,2]", ""), ""),
    (("[3,1]", ""), ValueError), (("[1, 2]", ""), ValueError),
    (("[0,1000000000000000000]", "(0,1000000000000000000)"),
     "[0,0] [1000000000000000000,1000000000000000000]"),
]


def cases(rnd):
    def iv():
        lo, hi = sorted((rnd.randint(-4, 6), rnd.randint(-4, 6)))
        return f"{rnd.choice('[(')}{lo},{hi}{rnd.choice('])')}"

    def s():
        return (" " * rnd.randint(1, 2)).join(iv() for _ in range(rnd.randint(0, 4)))

    out = [(s(), s()) for _ in range(400)]
    out += [(s() + rnd.choice([" [2,1]", " [1,2", " {1,2}", " [1;2]", " [1.5,2]"]), s()) for _ in range(20)]
    big = 10**18
    out.append((f"[-{big},{big}]", f"[0,0] ({big - 1},{big})"))
    return out
