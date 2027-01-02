FUNC = "edit_script"
PROMPT = """Scrivi `edit_script(a: list[str], b: list[str]) -> list`, senza `difflib`, che restituisce
lo script minimo per trasformare `a` in `b`.

Ogni passo è `["=", x]` (x comune), `["-", x]` (x tolto da a) o `["+", x]` (x aggiunto da b), in
ordine. Il numero totale di "-" e "+" deve essere il minimo possibile. In ogni blocco di modifiche
consecutive (tra due "=") tutti i "-" precedono tutti i "+".

Deve gestire liste di 100000 elementi con qualche centinaio di differenze in pochi secondi e con
memoria contenuta."""


def _distance(a, b):
    """Myers: numero minimo di inserimenti e cancellazioni."""
    n, m, v = len(a), len(b), {1: 0}
    for d in range(n + m + 1):
        for k in range(-d, d + 1, 2):
            x = v[k + 1] if k == -d or (k != d and v[k - 1] < v[k + 1]) else v[k - 1] + 1
            while x < n and x - k < m and a[x] == b[x - k]:
                x += 1
            v[k] = x
            if x >= n and x - k >= m:
                return d


def reference(a, b):
    # Basta per i controlli: il candidato è verificato da verify(), non per uguaglianza.
    return _distance(a, b)


def verify(args, expected, got):
    a, b = args
    if not all(isinstance(s, (list, tuple)) and len(s) == 2 and s[0] in ("=", "-", "+") for s in got):
        return False
    if [x for op, x in got if op != "+"] != a or [x for op, x in got if op != "-"] != b:
        return False
    if any(p[0] == "+" and q[0] == "-" for p, q in zip(got, got[1:])):
        return False
    return sum(op != "=" for op, _ in got) == expected


EXAMPLES = [
    ((list("abcabba"), list("cbabac")), 5), (([], []), 0), ((["a"], []), 1),
    ((list("abc"), list("abc")), 0), ((list("ab"), list("ba")), 2),
]


def cases(rnd):
    out = [([rnd.choice("abcd") for _ in range(rnd.randint(0, 12))],
            [rnd.choice("abcd") for _ in range(rnd.randint(0, 12))]) for _ in range(400)]
    for size, edits in ((3000, 100), (100000, 200)):
        a = [f"riga{rnd.randrange(size // 3)}" for _ in range(size)]
        b = list(a)
        for _ in range(edits):
            i = rnd.randrange(len(b))
            if rnd.random() < .5:
                del b[i]
            else:
                b.insert(i, f"nuova{rnd.randrange(50)}")
        out.append((a, b))
    return out
