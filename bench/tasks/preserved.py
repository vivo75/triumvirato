FUNC = "preserved_libs"
PROMPT = """Scrivi `preserved_libs(installed: dict, preserved: dict, removed: list[str],
added: dict) -> list[str]`: quali vecchie librerie condivise vanno tenute su disco dopo
un'operazione del gestore di pacchetti.

Un file è `{"abi": str, "soname": str | None, "needed": [str, ...]}`: l'ABI (per esempio
"x86_64" o "x86"), il soname che fornisce (None se non è una libreria) e i soname che richiede.
Una richiesta è soddisfatta solo da un file della stessa ABI.
- `installed`: `{pacchetto: {percorso: file}}`, ciò che è installato ora;
- `preserved`: `{percorso: file}`, librerie tenute in precedenza, che non appartengono a nessuno;
- `removed`: pacchetti da disinstallare (un nome non installato è un `ValueError`);
- `added`: `{pacchetto: {percorso: file}}`, pacchetti installati ora; uno già presente in
  `installed` viene sostituito per intero.
I percorsi di `installed` e `preserved` sono tutti distinti.

Dopo l'operazione sono "di proprietà" i file dei pacchetti rimasti e di quelli aggiunti. Sono
candidati a essere tenuti i file con soname dei pacchetti rimossi o sostituiti, e quelli di
`preserved`, purché il loro percorso non sia tra quelli di proprietà.
Un candidato va tenuto se e solo se serve: nessun file di proprietà fornisce la sua coppia
(ABI, soname), e quella coppia è richiesta da un file di proprietà oppure da un altro candidato
che va tenuto. Candidati che si richiedono solo tra loro non servono. Se più candidati forniscono
la stessa coppia richiesta, si tengono tutti.

Restituisce i percorsi da tenere, in ordine alfabetico. Deve gestire 50000 file in pochi
secondi, anche con catene di dipendenze molto lunghe."""


def reference(installed, preserved, removed, added):
    gone = set(removed)
    if not gone <= set(installed):
        raise ValueError("pacchetto non installato")
    gone |= set(added) & set(installed)
    owned = {}
    for name, files in installed.items():
        if name not in gone:
            owned.update(files)
    for files in added.values():
        owned.update(files)
    candidates = dict(preserved)
    for name in gone:
        candidates.update(installed[name])
    providers = {}
    for path, f in candidates.items():
        if f["soname"] is not None and path not in owned:
            providers.setdefault((f["abi"], f["soname"]), []).append(path)
    provided = {(f["abi"], f["soname"]) for f in owned.values() if f["soname"] is not None}
    wanted = [(f["abi"], s) for f in owned.values() for s in f["needed"]]
    keep, seen = [], set()
    while wanted:
        key = wanted.pop()
        if key in seen or key in provided:
            continue
        seen.add(key)
        for path in providers.get(key, ()):
            keep.append(path)
            wanted += [(key[0], s) for s in candidates[path]["needed"]]
    return sorted(keep)


def _f(soname=None, *needed, abi="x86_64"):
    return {"abi": abi, "soname": soname, "needed": list(needed)}


_I = {"ssl": {"/lib/ssl.1": _f("ssl.1", "z.1")}, "z": {"/lib/z.1": _f("z.1")},
      "curl": {"/bin/curl": _f(None, "ssl.1")}}
EXAMPLES = [
    (({}, {}, [], {}), []),
    ((_I, {}, ["ssl"], {}), ["/lib/ssl.1"]),
    ((_I, {}, ["ssl", "z"], {}), ["/lib/ssl.1", "/lib/z.1"]),
    ((_I, {}, ["ssl", "curl"], {}), []),
    ((_I, {}, [], {"ssl": {"/lib/ssl.3": _f("ssl.3")}}), ["/lib/ssl.1"]),
    ((_I, {}, [], {"ssl": {"/lib/ssl.1.1": _f("ssl.1")}}), []),
    ((_I, {}, ["ssl"], {"new": {"/lib32/ssl.1": _f("ssl.1", abi="x86")}}), ["/lib/ssl.1"]),
    ((_I, {"/old/a": _f("a.1", "b.1"), "/old/b": _f("b.1", "a.1")}, [], {}), []),
    ((_I, {"/old/a": _f("a.1")}, [], {"u": {"/bin/u": _f(None, "a.1")}}), ["/old/a"]),
    ((_I, {}, ["nope"], {}), ValueError),
]


def cases(rnd):
    sonames = ["a.1", "a.2", "b.1", "c.1", "d.1"]

    def files(tag, owner):
        out = {}
        for i in range(rnd.randint(1, 3)):
            path = f"/{rnd.choice(['lib', 'usr'])}/{tag}{owner}{i}"
            out[path] = _f(rnd.choice(sonames + [None, None]),
                           *rnd.sample(sonames, rnd.choice([0, 1, 1, 2])),
                           abi=rnd.choice(["x86_64", "x86_64", "x86"]))
        return out

    out = []
    for _ in range(450):
        names = "pqrst"[:rnd.randint(2, 5)]
        installed = {n: files("i", n) for n in names}
        old = files("o", "x") if rnd.random() < .5 else {}
        removed = rnd.sample(names, rnd.choice([0, 1, 1, 2]))
        added = {n: files("n", n) for n in rnd.sample(names + "uv", rnd.choice([0, 1, 1, 2]))}
        # A volte un pacchetto aggiunto riusa un percorso già esistente.
        paths = [p for fs in (*installed.values(), old) for p in fs]
        for fs in added.values():
            if rnd.random() < .3:
                fs[rnd.choice(paths)] = _f(rnd.choice(sonames + [None]))
        if rnd.random() < .04:
            removed = [*removed, "zz"]
        out.append((installed, old, removed, added))
    n = 50000
    chain = {"libs": {f"/l/{i:05}": _f(f"s{i}", f"s{i + 1}") for i in range(n)}}
    out.append(({**chain, "app": {"/bin/app": _f(None, "s0")}}, {}, ["libs"], {}))
    ring = {f"/old/{i:05}": _f(f"s{i}", f"s{(i + 1) % n}") for i in range(n)}
    out.append(({"app": {"/bin/app": _f(None, "other")}}, ring, [], {}))
    return out
