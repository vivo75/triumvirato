import operator
import re

FUNC = "solve"
PROMPT = """Scrivi `solve(repo: dict, wanted: list[str]) -> list`: un piccolo risolutore di dipendenze.

`repo[nome]` è l'elenco delle versioni di un pacchetto, ciascuna
`{"v": int, "slot": str, "deps": [clausola, ...]}`. Una clausola è un elenco di atomi alternativi:
ne basta uno. Un atomo è `nome`, `nome=3`, `nome>=3` o `nome<3`; un nome assente dal repo non
corrisponde a nulla. Un atomo che inizia con "!" è un blocco e forma sempre una clausola da solo:
nessun altro pacchetto scelto deve corrispondergli (il blocco non riguarda chi lo dichiara).
`wanted` è un elenco di atomi, ciascuno da soddisfare.

Restituisce l'elenco dei pacchetti da installare come coppie `[nome, versione]`, in qualunque
ordine, tali che:
- ogni atomo di `wanted` corrisponde ad almeno un pacchetto scelto;
- ogni clausola di ogni pacchetto scelto è soddisfatta;
- per ogni coppia (nome, slot) c'è al più una versione (versioni di slot diversi convivono).
Va bene una qualunque soluzione valida, anche con pacchetti in più. Se non ne esiste nessuna:
`ValueError`.

Deve rispondere in pochi secondi anche con migliaia di pacchetti, catene lunghe e molte scelte
che si escludono a vicenda."""

OPS = {"=": operator.eq, ">=": operator.ge, "<": operator.lt}


def _atom(text):
    m = re.fullmatch(r"([^=<>]+?)(?:(>=|=|<)([0-9]+))?", text)
    name, op, version = m.groups()
    return name, op, int(version) if op else None


def _matches(atom, name, version):
    n, op, v = atom
    return n == name and (op is None or OPS[op](version, v))


def _sat(n, clauses):
    """CDCL minimo: variabili 1..n, letterali interi; il modello, o None."""
    value = [0] * (n + 1)          # 1 vero, -1 falso, 0 libero
    level, reason = [0] * (n + 1), [None] * (n + 1)
    trail, starts, watch = [], [], {}

    def val(lit):
        return value[abs(lit)] if lit > 0 else -value[abs(lit)]

    def assign(lit, why):
        v = abs(lit)
        value[v], level[v], reason[v] = (1 if lit > 0 else -1), len(starts), why
        trail.append(lit)

    def add(clause):
        watch.setdefault(clause[0], []).append(clause)
        watch.setdefault(clause[1], []).append(clause)

    units = []
    for c in clauses:
        c = list(dict.fromkeys(c))
        if not c:
            return None
        if any(-x in c for x in c):
            continue
        units.append(c[0]) if len(c) == 1 else add(c)
    for u in units:
        if val(u) < 0:
            return None
        if not val(u):
            assign(u, None)
    head, nxt = 0, 1
    while True:
        conflict = None
        while head < len(trail) and conflict is None:
            false = -trail[head]
            head += 1
            watching, keep = watch.get(false, []), []
            for i, c in enumerate(watching):
                if c[0] == false:
                    c[0], c[1] = c[1], c[0]
                if val(c[0]) > 0:
                    keep.append(c)
                    continue
                for k in range(2, len(c)):
                    if val(c[k]) >= 0:
                        c[1], c[k] = c[k], c[1]
                        watch.setdefault(c[1], []).append(c)
                        break
                else:
                    keep.append(c)
                    if val(c[0]) < 0:
                        conflict = c
                        keep += watching[i + 1:]
                        break
                    assign(c[0], c)
            watch[false] = keep
        if conflict:
            if not starts:
                return None
            learnt, seen, count, lit, idx, c = [], set(), 0, None, len(trail) - 1, conflict
            while True:
                for q in c:
                    v = abs(q)
                    if q != lit and v not in seen and level[v]:
                        seen.add(v)
                        if level[v] == len(starts):
                            count += 1
                        else:
                            learnt.append(q)
                while abs(trail[idx]) not in seen:
                    idx -= 1
                lit = trail[idx]
                idx -= 1
                count -= 1
                if not count:
                    break
                c = reason[abs(lit)]
            learnt.sort(key=lambda q: -level[abs(q)])
            learnt.insert(0, -lit)
            back = level[abs(learnt[1])] if len(learnt) > 1 else 0
            while len(trail) > starts[back]:
                v = abs(trail.pop())
                value[v], reason[v] = 0, None
            del starts[back:]
            head, nxt = len(trail), 1
            if len(learnt) > 1:
                add(learnt)
                assign(learnt[0], learnt)
            else:
                assign(learnt[0], None)
            continue
        # Decisione: lasciare fuori il primo pacchetto non ancora deciso.
        while nxt <= n and value[nxt]:
            nxt += 1
        if nxt > n:
            return [v > 0 for v in value]
        starts.append(len(trail))
        assign(-nxt, None)


def reference(repo, wanted):
    packages = [(name, p) for name, versions in repo.items() for p in versions]
    var = {}
    by_name, slots = {}, {}
    for i, (name, p) in enumerate(packages, 1):
        by_name.setdefault(name, []).append((i, p["v"]))
        slots.setdefault((name, p["slot"]), []).append(i)

    def matching(text, skip=None):
        atom = _atom(text)
        return [i for i, v in by_name.get(atom[0], ()) if i != skip and _matches(atom, atom[0], v)]

    clauses = [matching(w) for w in wanted]
    for i, (name, p) in enumerate(packages, 1):
        for alternatives in p["deps"]:
            if alternatives[0].startswith("!"):
                clauses += [[-i, -j] for j in matching(alternatives[0][1:], skip=i)]
            else:
                clauses.append([-i] + [j for a in alternatives for j in matching(a)])
    for group in slots.values():
        clauses += [[-a, -b] for k, a in enumerate(group) for b in group[k + 1:]]
    model = _sat(len(packages), clauses)
    if model is None:
        raise ValueError("nessuna soluzione")
    return [[name, p["v"]] for i, (name, p) in enumerate(packages, 1) if model[i]]


def verify(args, expected, got):
    repo, wanted = args
    chosen = []
    for pair in got:
        name, version = pair
        found = [p for p in repo.get(name, ()) if p["v"] == version]
        if not found or type(version) is not int:
            return False
        chosen.append((name, version, found[0]))
    if len({(n, p["slot"]) for n, _, p in chosen}) != len(chosen):
        return False
    versions = {}
    for n, v, _ in chosen:
        versions.setdefault(n, []).append(v)

    def count(text):
        atom = _atom(text)
        return sum(_matches(atom, atom[0], v) for v in versions.get(atom[0], ()))

    if not all(count(w) for w in wanted):
        return False
    for name, version, p in chosen:
        for alternatives in p["deps"]:
            if alternatives[0].startswith("!"):
                atom = _atom(alternatives[0][1:])
                if count(alternatives[0][1:]) > _matches(atom, name, version):
                    return False
            elif not any(count(a) for a in alternatives):
                return False
    return True


def _p(v, *deps, slot="0"):
    return {"v": v, "slot": slot, "deps": [[d] if isinstance(d, str) else list(d) for d in deps]}


_NUM = {"p1": [_p(1, "q22>=2")], "q22": [_p(2)]}
_BASE = {"a": [_p(1, "b"), _p(2, "b>=2")], "b": [_p(1), _p(2, "!c")], "c": [_p(1)]}
# La soluzione attesa è una delle possibili: conta solo che ne esista una.
EXAMPLES = [
    (({}, []), []),
    ((_NUM, ["p1"]), [["p1", 1], ["q22", 2]]),
    (({"a": [_p(1)]}, ["a"]), [["a", 1]]),
    (({"a": [_p(1)]}, ["b"]), ValueError),
    (({"a": [_p(1, "!a")]}, ["a"]), [["a", 1]]),
    ((_BASE, ["a=2", "c"]), ValueError),
    (({"a": [_p(1, ["x", "b"])], "b": [_p(1)]}, ["a"]), [["a", 1], ["b", 1]]),
    (({"a": [_p(1), _p(2)]}, ["a=1", "a=2"]), ValueError),
    (({"a": [_p(1), _p(2, slot="2")]}, ["a=1", "a=2"]), [["a", 1], ["a", 2]]),
]


def cases(rnd):
    def small():
        names = "abcdef"[:rnd.randint(2, 6)]

        def atom():
            n = rnd.choice(names)
            return rnd.choice([n, n, f"{n}={rnd.randint(1, 3)}", f"{n}>={rnd.randint(1, 3)}",
                               f"{n}<{rnd.randint(2, 3)}"])

        repo = {}
        for n in names:
            repo[n] = []
            for v in range(1, rnd.randint(2, 4)):
                deps = [[atom() for _ in range(rnd.choice([1, 1, 2]))]
                        for _ in range(rnd.choice([0, 1, 1, 2]))]
                deps += [["!" + atom()] for _ in range(rnd.choice([0, 0, 1]))]
                repo[n].append(_p(v, *deps, slot=rnd.choice(["0", "0", "0", str(v)])))
        return repo, [atom() for _ in range(rnd.randint(1, 3))]

    out = [small() for _ in range(350)]
    # Catena lunga: la versione più nuova di ogni anello porta in un vicolo cieco.
    n = 3000
    repo = {f"n{i}": [_p(1, f"n{i + 1}"), _p(2, f"n{i + 1}", "!base")] for i in range(n)}
    repo |= {f"n{n}": [_p(1)], "base": [_p(1)]}
    out.append((repo, ["n0", "base"]))
    for k in (24, 40):
        # k scelte indipendenti, poi un conflitto che non dipende da nessuna di esse.
        free = {f"c{i:02}": [_p(v) for v in (1, 2, 3)] for i in range(k)}
        tail = {"x": [_p(1, "!y")], "y": [_p(1)], "z": [_p(1, "x", "y")]}
        names = [*free, "z"]
        out.append((free | tail, names))
        tail = {"x": [_p(1, "!y"), _p(2)], "y": [_p(1)], "z": [_p(1, "x", "y")]}
        out.append((free | tail, names))
    # Fino a otto pacchetti, ciascuno da mettere in un posto diverso.
    for pigeons, holes in ((6, 6), (7, 6), (8, 7)):
        repo = {f"h{h}": [_p(q) for q in range(pigeons)] for h in range(holes)}
        repo |= {f"q{q}": [_p(1, [f"h{h}={q}" for h in range(holes)])] for q in range(pigeons)}
        out.append((repo, [f"q{q}" for q in range(pigeons)]))
    return out
