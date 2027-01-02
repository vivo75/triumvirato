FUNC = "glob_match"
PROMPT = r"""Scrivi `glob_match(pattern: str, path: str) -> bool`, senza usare `fnmatch`, `glob`,
`pathlib` né `re.escape`/traduzioni equivalenti della libreria.

Pattern e percorso si dividono prima di tutto su ogni "/" in segmenti. Un segmento vuoto (stringa
vuota, "/" iniziale o finale, "//") in pattern o percorso è un errore (`ValueError`).
Dentro un segmento: `?` un carattere; `*` zero o più caratteri; `[abc]`, `[a-z]`, `[!a-z]` un
carattere della classe (o fuori dalla classe con "!"); una "]" come primo carattere della classe è
letterale; "-" è letterale se primo o ultimo; dentro una classe "\" è un carattere come gli altri;
fuori dalle classi `\x` è il carattere x letterale. Un segmento del pattern uguale a `**` vale zero
o più segmenti interi del percorso; `**` dentro un segmento più lungo vale come `*`.
Un segmento del percorso che inizia con "." è abbinato solo da un segmento del pattern che inizia
con un "." letterale (anche scritto `\.`); né `*`, `?`, le classi né `**` lo abbinano.

Errori (`ValueError`): classe non chiusa, "\" finale in un segmento, intervallo rovesciato come
`z-a`. Il pattern va validato tutto, anche quando il risultato sarebbe già deciso. Deve rispondere
in pochi secondi anche con pattern come `a*a*a*a*a*a*a*a*b` su 5000 "a"."""


def _compile(seg):
    out, i = [], 0
    while i < len(seg):
        c = seg[i]
        if c == "*":
            if not out or out[-1] != "*":
                out.append("*")
            i += 1
        elif c == "?":
            out.append(lambda ch: True)
            i += 1
        elif c == "\\":
            if i + 1 >= len(seg):
                raise ValueError(seg)
            out.append(seg[i + 1].__eq__)
            i += 2
        elif c == "[":
            j = i + 1
            neg = seg[j:j + 1] == "!"
            j += neg
            end = seg.find("]", j + 1)
            if end < 0:
                raise ValueError(seg)
            body, ranges, k = seg[j:end], [], 0
            while k < len(body):
                if k + 2 < len(body) and body[k + 1] == "-":
                    if body[k] > body[k + 2]:
                        raise ValueError(seg)
                    ranges.append((body[k], body[k + 2]))
                    k += 3
                else:
                    ranges.append((body[k], body[k]))
                    k += 1
            out.append(lambda ch, r=ranges, n=neg: any(a <= ch <= b for a, b in r) != n)
            i = end + 1
        else:
            out.append(c.__eq__)
            i += 1
    return out


def _seg(toks, dot, name):
    if name.startswith(".") and not dot:
        return False
    i = j = 0
    star, mark = -1, 0
    while j < len(name):
        if i < len(toks) and toks[i] == "*":
            star, mark, i = i, j, i + 1
        elif i < len(toks) and toks[i](name[j]):
            i, j = i + 1, j + 1
        elif star >= 0:
            mark += 1
            i, j = star + 1, mark
        else:
            return False
    return all(t == "*" for t in toks[i:])


def reference(pattern, path):
    ps, names = pattern.split("/"), path.split("/")
    if not all(ps) or not all(names):
        raise ValueError("segmento vuoto")
    comp = [None if p == "**" else (_compile(p), p.startswith(".") or p.startswith("\\.")) for p in ps]
    reach = [True] + [False] * len(names)
    for c in comp:
        if c is None:
            for k, name in enumerate(names):
                if reach[k] and not name.startswith("."):
                    reach[k + 1] = True
        else:
            reach = [False] + [reach[k] and _seg(c[0], c[1], n) for k, n in enumerate(names)]
    return reach[-1]


EXAMPLES = [
    (("a/**/b", "a/b"), True), (("a/**", "a"), True), (("**", "a/.b"), False),
    (("*", ".x"), False), ((".*", ".x"), True), ((r"\.x", ".x"), True), (("[.]x", ".x"), False),
    (("a*c", "abbbc"), True), (("a?c", "a/c"), False), (("[]a]", "]"), True),
    (("[!a-c]", "d"), True), (("[a-]", "-"), True), ((r"\*", "*"), True), ((r"\*", "a"), False),
    (("x**y", "xaay"), True), (("x/[z-a]", "y"), ValueError), (("[ab", "a"), ValueError),
    (("a\\", "a"), ValueError), (("a//b", "a"), ValueError), (("a", "/a"), ValueError),
]


def cases(rnd):
    atoms = ["a", "b", ".", "*", "*", "?", "[ab]", "[!a]", "[a-b]", "[]a]", r"\*", r"\.", "-"]
    out = []
    for _ in range(500):
        pat = "/".join("**" if rnd.random() < .2 else
                       "".join(rnd.choice(atoms) for _ in range(rnd.randint(1, 3)))
                       for _ in range(rnd.randint(1, 3)))
        path = "/".join("".join(rnd.choice("aabb.-*]") for _ in range(rnd.randint(1, 3)))
                        for _ in range(rnd.randint(1, 3)))
        if rnd.random() < .08:
            pat += rnd.choice(["[", "\\", "/", "[b-a]"])
        out.append((pat, path))
    out.append(("a*a*a*a*a*a*a*a*b", "a" * 5000))
    out.append(("/".join(["**"] * 8 + ["z"]), "/".join("a" * 300)))
    return out
