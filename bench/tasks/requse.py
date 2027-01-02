import itertools
import re

FUNC = "required_use"
PROMPT = """Scrivi `required_use(expr: str, use: list[str]) -> list`, sul `REQUIRED_USE` di Gentoo.
Restituisce la coppia `[violazioni, modifiche]`.

Sintassi (token separati da spazi bianchi): `flag` (deve essere attiva), `!flag` (deve essere
spenta), `( ... )` (tutti), `|| ( ... )` (almeno uno), `^^ ( ... )` (esattamente uno),
`?? ( ... )` (al più uno), `flag? ( ... )` e `!flag? ( ... )` (il contenuto è richiesto, tutto,
solo se la condizione è vera). Il livello superiore è un "tutti".
Nome di flag: `[A-Za-z0-9][A-Za-z0-9+_@-]*`.

Soddisfazione:
- un condizionale con condizione falsa, dentro un "tutti", è soddisfatto;
- dentro `||`, `^^` o `??` un condizionale con condizione falsa non conta: è come se non ci fosse;
- un condizionale con condizione vera vale quanto il suo contenuto preso come "tutti";
- dopo aver tolto i condizionali falsi, un `||` o un `^^` senza scelte NON è soddisfatto, un `??`
  senza scelte sì;
- `( )`, e una parentesi o un condizionale vero che restano senza contenuto dopo aver tolto i
  condizionali falsi, sono soddisfatti e contano come scelta in `||`, `^^` e `??`.

`violazioni` è la stringa (token separati da un solo spazio) che mostra solo ciò che è violato:
- dentro un "tutti" (livello superiore, parentesi, condizionali) si tengono solo i figli violati;
- una parentesi semplice `( ... )` dentro un "tutti" sparisce e lascia al suo posto i figli violati;
- un condizionale violato si scrive `flag? ( figli violati )`;
- un gruppo `||`, `^^`, `??` violato si scrive per intero, esattamente come nell'originale
  (condizionali falsi e parentesi compresi);
- se `expr` è soddisfatta, la stringa è vuota.

`modifiche` è l'elenco ordinato delle flag da invertire (accendere se spente, spegnere se accese)
per soddisfare `expr`: il minor numero possibile e, a parità di numero, la lista ordinata
alfabeticamente più piccola. `[]` se già soddisfatta, `None` se nessuna scelta la soddisfa. Si
possono invertire solo le flag che compaiono in `expr`, che sono al massimo 16 distinte.

Sintassi errata (parentesi, operatore senza "(", nome di flag non valido): `ValueError`."""

FLAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9+_@-]*")


def _parse(expr):
    """Albero di (operatore, figli); le foglie sono ("flag", nome, voluta)."""
    tokens, root = expr.split(), []
    stack, pending = [root], None
    for token in tokens:
        if pending is not None:
            if token != "(":
                raise ValueError(expr)
            node = (pending, [])
            stack[-1].append(node)
            stack.append(node[1])
            pending = None
        elif token == "(":
            node = ("all", [])
            stack[-1].append(node)
            stack.append(node[1])
        elif token == ")":
            if len(stack) == 1:
                raise ValueError(expr)
            stack.pop()
        elif token in ("||", "^^", "??"):
            pending = token
        else:
            condition = token.endswith("?")
            name = token.removesuffix("?")
            wanted = not name.startswith("!")
            name = name.removeprefix("!")
            if not FLAG.fullmatch(name):
                raise ValueError(expr)
            if condition:
                pending = ("if", name, wanted)
            else:
                stack[-1].append(("flag", name, wanted))
    if pending is not None or len(stack) != 1:
        raise ValueError(expr)
    return root


def _holds(node, use):
    if node[0] == "flag":
        return (node[1] in use) == node[2]
    op, children = node
    if isinstance(op, tuple):   # condizionale dentro un "tutti"
        return (op[1] in use) != op[2] or all(_holds(c, use) for c in children)
    if op == "all":
        return all(_holds(c, use) for c in children)
    live = [c for c in children
            if c[0] == "flag" or not isinstance(c[0], tuple) or (c[0][1] in use) == c[0][2]]
    count = sum(_holds(c, use) for c in live)
    return count >= 1 if op == "||" else count == 1 if op == "^^" else count <= 1


def _text(node):
    if node[0] == "flag":
        return ("" if node[2] else "!") + node[1]
    op, children = node
    if isinstance(op, tuple):
        head = [f"{'' if op[2] else '!'}{op[1]}?"]
    else:
        head = [] if op == "all" else [op]
    return " ".join(head + ["("] + [_text(c) for c in children] + [")"])


def _violations(nodes, use):
    out = []
    for node in nodes:
        if _holds(node, use):
            continue
        if node[0] == "all":
            out += _violations(node[1], use)
        elif isinstance(node[0], tuple):
            inner = _violations(node[1], use)
            head = f"{'' if node[0][2] else '!'}{node[0][1]}?"
            out.append(" ".join([head, "("] + inner + [")"]))
        else:
            out.append(_text(node))
    return out


def _flags(nodes, out):
    for node in nodes:
        if node[0] == "flag":
            out.add(node[1])
        else:
            if isinstance(node[0], tuple):
                out.add(node[0][1])
            _flags(node[1], out)
    return out


def reference(expr, use):
    tree = _parse(expr)
    flags = sorted(_flags(tree, set()))
    base = set(use)
    changes = None
    for size in range(len(flags) + 1):
        for chosen in itertools.combinations(flags, size):
            trial = base.symmetric_difference(chosen)
            if all(_holds(n, trial) for n in tree):
                changes = list(chosen)
                break
        if changes is not None:
            break
    return [" ".join(_violations(tree, base)), changes]


EXAMPLES = [
    (("", []), ["", []]), (("a !b", ["b"]), ["a !b", ["a", "b"]]),
    (("|| ( a b )", []), ["|| ( a b )", ["a"]]), (("^^ ( a b )", ["a", "b"]), ["^^ ( a b )", ["a"]]),
    (("?? ( a b c )", ["c", "b"]), ["?? ( a b c )", ["b"]]),
    (("x? ( a b )", ["x", "a"]), ["x? ( b )", ["b"]]), (("x? ( a )", []), ["", []]),
    (("( a b ) c", ["a"]), ["b c", ["b", "c"]]), (("|| ( x? ( a ) )", []),
                                                ["|| ( x? ( a ) )", ["a", "x"]]),
    (("?? ( x? ( a ) )", []), ["", []]), (("a !a", []), ["a", None]),
    (("|| ( )", []), ["|| ( )", None]),
    (("y? ( || ( a ( b c ) ) d )", ["y", "b", "d"]), ["y? ( || ( a ( b c ) ) )", ["a"]]),
    (("a? b", []), ValueError), (("|| a", []), ValueError), (("( a", []), ValueError),
    (("-a", []), ValueError),
]


def cases(rnd):
    def node(depth, flags):
        kind = rnd.randrange(8 if depth < 3 else 3)
        if kind < 3:
            return rnd.choice(["", "!"]) + rnd.choice(flags)
        body = " ".join(node(depth + 1, flags) for _ in range(rnd.choice([0, 1, 2, 2, 3])))
        head = ["||", "^^", "??", "", f"{rnd.choice(['', '!'])}{rnd.choice(flags)}?"][kind - 3]
        return " ".join(x for x in (head, "(", body, ")") if x)

    out = []
    for i in range(700):
        flags = list("abcdef")[:rnd.randint(2, 6)]
        expr = " ".join(node(0, flags) for _ in range(rnd.randint(1, 4)))
        if i % 20 == 0:
            expr = expr.replace("(", "", 1) if "(" in expr else expr + " )"
        out.append((expr, rnd.sample(flags, rnd.randint(0, len(flags)))))
    # Sedici flag: la ricerca per forza bruta deve comunque stare nei tempi.
    names = [f"f{i:02}" for i in range(16)]
    for _ in range(8):
        parts = [f"^^ ( {names[i]} {names[i + 1]} )" for i in range(0, 16, 2)]
        parts += [f"{rnd.choice(names)}? ( {rnd.choice(['', '!'])}{rnd.choice(names)} )"
                  for _ in range(6)]
        out.append((" ".join(parts), rnd.sample(names, 5)))
    return out
