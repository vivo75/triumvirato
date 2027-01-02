import re

FUNC = "reduce_deps"
PROMPT = """Scrivi `reduce_deps(dep: str, use: list[str]) -> list`, che riduce una stringa di dipendenze
in stile Gentoo secondo le USE flag attive.

Sintassi (token separati da spazi bianchi): un atomo è un token senza "(" o ")", diverso da "||"
e che non termina con "?"; i gruppi sono `( ... )`, `|| ( ... )`, `flag? ( ... )`, `!flag? ( ... )`.
Il nome di una flag rispetta `[A-Za-z0-9][A-Za-z0-9+_@-]*`.

Risultato: una lista (il livello superiore è un "tutti insieme") di elementi. Un atomo è una
stringa; un'alternativa è `["||", x, y, ...]`; un gruppo "tutti insieme" che compare come scelta di
un'alternativa è `["&&", x, y, ...]`. La riduzione procede dal basso verso l'alto:
- un condizionale non attivo scompare; un condizionale attivo si comporta come un gruppo `( ... )`;
- fuori da un "||", gli elementi di un gruppo si fondono in quelli che lo contengono;
- dentro un "||", un gruppo vuoto scompare, un gruppo di un solo elemento diventa quell'elemento,
  un gruppo di due o più diventa `["&&", ...]`;
- un "||" che è scelta diretta di un altro "||" (anche dopo le riduzioni) vi si fonde;
- un "||" senza scelte scompare; con una sola scelta è sostituito da essa, e se quella scelta è un
  "&&" fuori da un "||" i suoi elementi si fondono in quelli che lo contengono.
L'ordine è quello della stringa; i duplicati restano.

Errori (`ValueError`), anche dentro condizionali non attivi: parentesi non bilanciate; "||" o
"flag?" non seguiti da "("; nome di flag non valido; token che contiene "(" o ")" insieme ad altro.
La stringa vuota dà `[]`. Devono funzionare anche 5000 gruppi annidati."""


def reference(dep, use):
    use = set(use)
    # pila di (tipo, attivo, elementi); gli elementi sono quelli "di un contesto tutti insieme"
    stack = [("all", True, [])]
    pending = None
    for tok in dep.split():
        if pending and tok != "(":
            raise ValueError(tok)
        if tok == "(":
            kind, active = pending or ("all", True)
            stack.append((kind, active, []))
            pending = None
        elif tok == ")":
            if len(stack) == 1:
                raise ValueError(")")
            kind, active, items = stack.pop()
            if not active:
                continue
            pkind, _, parent = stack[-1]
            if kind == "any":
                if not items:
                    continue
                item = items[0] if len(items) == 1 else ["||", *items]
                items = [item]
                if isinstance(item, list) and item[0] == "&&" and pkind != "any":
                    items = item[1:]
            if pkind != "any":
                parent.extend(items)
                continue
            if not items:
                continue
            item = items[0] if len(items) == 1 else ["&&", *items]
            if isinstance(item, list) and item[0] == "||":
                parent.extend(item[1:])
            else:
                parent.append(item)
        elif tok == "||":
            pending = ("any", True)
        elif "(" in tok or ")" in tok:
            raise ValueError(tok)
        elif tok.endswith("?"):
            name = tok[:-1]
            neg = name.startswith("!")
            name = name[1:] if neg else name
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+_@-]*", name):
                raise ValueError(tok)
            pending = ("all", (name in use) != neg)
        else:
            stack[-1][2].append(tok)
    if pending or len(stack) != 1:
        raise ValueError("incompleta")
    return stack[0][2]


EXAMPLES = [
    (("a b", []), ["a", "b"]),
    (("x? ( a ) !x? ( b )", ["x"]), ["a"]),
    (("|| ( a ( b c ) )", []), [["||", "a", ["&&", "b", "c"]]]),
    (("|| ( ( a b ) )", []), ["a", "b"]),
    (("|| ( x? ( a ) b )", []), ["b"]),
    (("|| ( a || ( b c ) )", []), [["||", "a", "b", "c"]]),
    (("|| ( a ( || ( b c ) ) )", []), [["||", "a", "b", "c"]]),
    (("|| ( x? ( a ) )", []), []),
    (("( a ( b ) )", []), ["a", "b"]),
    (("x? ( ( a )", []), ValueError),
    (("x? a", []), ValueError),
    (("!? ( a )", []), ValueError),
]


def cases(rnd):
    def node(d):
        r = rnd.random()
        if d > 2 or r < .45:
            return rnd.choice("abcdef")
        head = rnd.choice(["", "|| ", "|| ", "x? ", "!x? ", "y? ", "!y? "])
        return head + "( " + " ".join(node(d + 1) for _ in range(rnd.randint(0, 3))) + " )"

    out = []
    for _ in range(300):
        s = " ".join(node(0) for _ in range(rnd.randint(0, 3)))
        if rnd.random() < .1:
            t = s.split()
            t.insert(rnd.randint(0, len(t)), rnd.choice([")", "(", "||", "x?", "(a", "_q?"]))
            s = " ".join(t)
        out.append((s, rnd.sample(["x", "y"], rnd.randint(0, 2))))
    out.append(("( " * 5000 + "a" + " )" * 5000, []))
    return out
