import re

FUNC = "evaluate"
PROMPT = """Scrivi `evaluate(s: str) -> int`, un valutatore di espressioni intere, senza `eval`,
`exec`, `compile` né il modulo `ast`.

Token: interi non negativi (solo cifre ASCII), `+ - * / % **`, parentesi; spazi e tab sono ammessi
tra i token. `+` e `-` esistono anche come operatori unari, ripetibili. Precedenza, dalla più
alta: `**` (associativo a destra, più forte di un unario alla sua sinistra: `-2**2` vale -4; il suo
esponente può iniziare con un unario), unari, `* / %`, `+ -` binari. `/` tronca verso zero e `a % b`
vale `a - b*(a/b)`. I risultati sono esatti per interi di qualunque grandezza prodotta dai calcoli.

Errori (`ValueError`): sintassi non valida, altri caratteri, divisione o modulo per zero, esponente
negativo o maggiore di 1000. `0**0` vale 1.
Devono funzionare espressioni con 5000 parentesi annidate e 5000 unari consecutivi."""

PREC = {"+": 1, "-": 1, "*": 2, "/": 2, "%": 2, "u-": 3, "u+": 3, "**": 4}


def reference(s):
    toks = re.findall(r"[0-9]+|\*\*|[-+*/%()]|[^ \t]", s)
    vals, ops, want = [], [], True

    def apply():
        op = ops.pop()
        b = vals.pop()
        if op[0] == "u":
            vals.append(-b if op == "u-" else b)
            return
        a = vals.pop()
        if op in "/%":
            if b == 0:
                raise ValueError("zero")
            q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            vals.append(q if op == "/" else a - b * q)
        elif op == "**":
            if not 0 <= b <= 1000:
                raise ValueError("esponente")
            vals.append(a ** b)
        else:
            vals.append(a + b if op == "+" else a - b if op == "-" else a * b)

    for t in toks:
        if t[0] in "0123456789":
            if not want:
                raise ValueError(t)
            vals.append(int(t))
            want = False
        elif want:
            if t == "(":
                ops.append(t)
            elif t in ("+", "-"):
                ops.append("u" + t)
            else:
                raise ValueError(t)
        elif t == ")":
            while ops and ops[-1] != "(":
                apply()
            if not ops:
                raise ValueError(t)
            ops.pop()
        elif t in PREC:
            while ops and ops[-1] != "(" and (PREC[ops[-1]] > PREC[t]
                                              or (PREC[ops[-1]] == PREC[t] and t != "**")):
                apply()
            ops.append(t)
            want = True
        else:
            raise ValueError(t)
    if want:
        raise ValueError("incompleta")
    while ops:
        if ops[-1] == "(":
            raise ValueError("(")
        apply()
    return vals[0]


EXAMPLES = [
    (("-2**2",), -4), (("2**3**2",), 512), (("(-2)**2",), 4), (("-7/2",), -3), (("-7%2",), -1),
    (("7%-2",), 1), (("0**0",), 1), (("2**-0",), 1), (("2**-1",), ValueError), (("1 2",), ValueError),
    (("",), ValueError), (("1/0",), ValueError), (("2*-3",), -6), (("--+-1",), -1),
    (("10**30/7",), 10**30 // 7), (("1.5",), ValueError), (("()",), ValueError),
]


def cases(rnd):
    def e(d):
        if d > 3 or rnd.random() < .35:
            return str(rnd.choice([0, 1, 2, 3, 7, 10, 123456789012345678]))
        k = rnd.random()
        if k < .15:
            return rnd.choice("-+") + e(d + 1)
        if k < .3:
            return "(" + e(d + 1) + ")"
        if k < .4:
            return e(d + 1) + "**" + str(rnd.randint(0, 5))
        return e(d + 1) + rnd.choice(["+", "-", "*", "/", "%", " / ", "\t- "]) + e(d + 1)

    out = []
    for _ in range(400):
        s = e(0)
        if rnd.random() < .1:
            i = rnd.randint(0, len(s))
            s = s[:i] + rnd.choice(["(", ")", "*", " 4 ", ".", "a", "\n", "**"]) + s[i:]
        out.append((s,))
    out += [("(" * 5000 + "1" + ")" * 5000,), ("-" * 5000 + "3",), ("1" + "+1" * 20000,)]
    return out
