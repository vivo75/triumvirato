import re

FUNC = "match_atom"
PROMPT = """Scrivi `match_atom(atom: str, pkg: dict, parent_use: list[str]) -> bool`: dice se il
pacchetto `pkg` soddisfa l'atomo Gentoo `atom`. `pkg` ha le chiavi "cpv" (per esempio
"dev-lang/python-3.12.1_rc2-r1"), "slot", "subslot", "iuse" (flag che il pacchetto possiede) e
"use" (flag attive, un sottoinsieme di "iuse"). `parent_use` sono le flag attive del pacchetto che
ha scritto l'atomo.

Forma dell'atomo, senza spazi: [operatore]categoria/nome[-versione][*][:slot][[use]]
- operatore: `=` `>=` `<=` `>` `<` `~`. La versione c'è se e solo se c'è l'operatore.
- categoria: `[A-Za-z0-9_][A-Za-z0-9+_.-]*`. Nome: `[A-Za-z0-9_][A-Za-z0-9+_-]*`, e non può
  finire con "-" seguito da una versione valida.
- versione: numeri separati da ".", poi al più una lettera minuscola, poi zero o più suffissi
  `_alpha`, `_beta`, `_pre`, `_rc`, `_p` (ciascuno con numero facoltativo), poi `-rN` facoltativo.
- `*` è ammesso solo con `=`. Con `~` non si può scrivere la revisione.
- slot: `:S` (stesso slot), `:S/T` (stesso slot e sub-slot), `:S=` o `:S/T=` (come senza "="),
  `:=` e `:*` (qualsiasi). S e T: `[A-Za-z0-9_][A-Za-z0-9+_.-]*`.
- use: elenco non vuoto separato da virgole. Ogni voce è `f`, `-f`, `f?`, `!f?`, `f=` o `!f=`,
  con un default facoltativo `(+)` o `(-)` subito dopo il nome: `f(+)?`, `-f(-)`.
  Nome di flag: `[A-Za-z0-9][A-Za-z0-9+_@-]*`.

Confronto delle versioni (PMS, "Version Comparison"):
1. primo numero: confronto intero;
2. numeri successivi, a coppie: se uno dei due inizia con "0" si tolgono gli zeri finali da
   entrambi e si confrontano come stringhe, altrimenti come interi; se le coppie comuni sono
   uguali, ha versione maggiore chi ha più numeri;
3. lettera: assente < a < b < ...;
4. suffissi a coppie: `_alpha` < `_beta` < `_pre` < `_rc` < `_p`, poi il numero del suffisso
   (assente = 0). Se uno ha un suffisso in più: è maggiore se quel suffisso è `_p`, minore
   altrimenti;
5. revisione (assente = r0).
`~` ignora la revisione del pacchetto. `=` con `*` confronta il testo: la versione del pacchetto
(revisione compresa) deve iniziare con quella dell'atomo, e subito dopo deve esserci la fine,
oppure ".", "_", "-", oppure un passaggio da cifra a non cifra o viceversa.

Voci use:
- `f`: f attiva; `-f`: f spenta;
- `f?`: se f è in parent_use vale `f`, altrimenti nessun vincolo;
- `!f?`: se f non è in parent_use vale `-f`, altrimenti nessun vincolo;
- `f=`: vale `f` se f è in parent_use, altrimenti `-f`;
- `!f=`: vale `-f` se f è in parent_use, altrimenti `f`.
Se un vincolo riguarda una flag che non è in "iuse" del pacchetto: con `(+)` la si considera
attiva, con `(-)` spenta, senza default l'atomo non è soddisfatto.
Una voce che non impone vincoli non guarda "iuse": la flag può mancare.

Nell'elenco use ogni flag compare al più una volta.

Atomo malformato: `ValueError`."""

VERSION = r"[0-9]+(?:\.[0-9]+)*[a-z]?(?:_(?:alpha|beta|pre|rc|p)[0-9]*)*(?:-r[0-9]+)?"
NAME = r"[A-Za-z0-9_][A-Za-z0-9+_-]*"
SLOT = r"[A-Za-z0-9_][A-Za-z0-9+_.-]*"
ATOM = re.compile(
    rf"(>=|<=|>|<|=|~)?([A-Za-z0-9_][A-Za-z0-9+_.-]*)/([A-Za-z0-9+_.-]+?)(\*)?"
    rf"(?::(\*|=|{SLOT}(?:/{SLOT})?=?))?(?:\[([^\[\]]*)\])?")
USE = re.compile(r"([-!])?([A-Za-z0-9][A-Za-z0-9+_@-]*)(\([+-]\))?([?=])?")


def _split(text, versioned):
    """(nome, versione); ValueError se non è un nome o nome-versione valido."""
    version = None
    if versioned:
        m = re.fullmatch(rf"(.+?)-({VERSION})", text)
        if not m:
            raise ValueError(text)
        text, version = m.groups()
    if not re.fullmatch(NAME, text) or re.search(rf"-(?:{VERSION})$", text):
        raise ValueError(text)
    return text, version


def _key(version):
    m = re.fullmatch(r"([0-9.]+)([a-z]?)((?:_[a-z]+[0-9]*)*)(?:-r([0-9]+))?", version)
    numbers, letter, suffixes, revision = m.groups()
    rank = {"alpha": 0, "beta": 1, "pre": 2, "rc": 3, "p": 5}
    tail = [(rank[n], int(d or 0)) for n, d in re.findall(r"_([a-z]+)([0-9]*)", suffixes)]
    return numbers.split("."), letter, tail, int(revision or 0)


def _compare(x, y):
    (n1, l1, s1, r1), (n2, l2, s2, r2) = _key(x), _key(y)
    sign = lambda a, b: (a > b) - (a < b)
    if c := sign(int(n1[0]), int(n2[0])):
        return c
    for a, b in zip(n1[1:], n2[1:]):
        if a[0] == "0" or b[0] == "0":
            c = sign(a.rstrip("0"), b.rstrip("0"))
        else:
            c = sign(int(a), int(b))
        if c:
            return c
    if c := sign(len(n1), len(n2)) or sign(l1, l2):
        return c
    # (4, 0) sta per "nessun suffisso": sopra _rc e sotto _p.
    for i in range(max(len(s1), len(s2))):
        a = s1[i] if i < len(s1) else (4, 0)
        b = s2[i] if i < len(s2) else (4, 0)
        if c := sign(a, b):
            return c
    return sign(r1, r2)


def reference(atom, pkg, parent_use):
    m = ATOM.fullmatch(atom)
    if not m:
        raise ValueError(atom)
    op, category, package, star, slot, use = m.groups()
    name, version = _split(package, bool(op))
    if star and op != "=" or op == "~" and re.search(r"-r[0-9]+$", version):
        raise ValueError(atom)
    wanted, named = [], set()
    if use is not None:
        for item in use.split(","):
            u = USE.fullmatch(item)
            if not u:
                raise ValueError(atom)
            sign, flag, default, cond = u.groups()
            if sign == "-" and cond or sign == "!" and not cond or flag in named:
                raise ValueError(atom)
            named.add(flag)
            has = flag in parent_use
            if cond == "?":
                if has == (sign == "!"):
                    continue
                value = sign != "!"
            elif cond == "=":
                value = has != (sign == "!")
            else:
                value = sign != "-"
            wanted.append((flag, value, default))

    pcat, prest = pkg["cpv"].split("/")
    pname, pversion = _split(prest, True)
    if (category, name) != (pcat, pname):
        return False
    if star:
        if not pversion.startswith(version):
            return False
        after = pversion[len(version):len(version) + 1]
        if after and after not in "._-" and after.isdigit() == version[-1].isdigit():
            return False
    elif op == "~":
        if _compare(re.sub(r"-r[0-9]+$", "", pversion), version):
            return False
    elif op:
        c = _compare(pversion, version)
        if not {"=": c == 0, ">": c > 0, "<": c < 0, ">=": c >= 0, "<=": c <= 0}[op]:
            return False
    if slot and slot not in ("*", "="):
        s, _, t = slot.removesuffix("=").partition("/")
        if s != pkg["slot"] or t and t != pkg["subslot"]:
            return False
    for flag, value, default in wanted:
        if flag in pkg["iuse"]:
            if (flag in pkg["use"]) != value:
                return False
        elif default is None or (default == "(+)") != value:
            return False
    return True


def _pkg(cpv, slot="0", subslot=None, iuse=(), use=()):
    return {"cpv": cpv, "slot": slot, "subslot": subslot or slot, "iuse": list(iuse),
            "use": list(use)}


_P = _pkg("dev-lang/py-3.10.2-r1", "3.10", "3.10a", ["a", "b"], ["a"])
EXAMPLES = [
    (("dev-lang/py", _P, []), True), (("=dev-lang/py-3.1*", _P, []), False),
    (("=dev-lang/py-3.10*", _P, []), True), (("~dev-lang/py-3.10.2", _P, []), True),
    ((">dev-lang/py-3.10.2", _P, []), True), (("<dev-lang/py-3.10.10", _P, []), True),
    (("dev-lang/py:3.10/3.10a=", _P, []), True), (("dev-lang/py:3", _P, []), False),
    (("dev-lang/py[a,-b]", _P, []), True), (("dev-lang/py[c]", _P, []), False),
    (("dev-lang/py[c(+)]", _P, []), True), (("dev-lang/py[b?]", _P, []), True),
    (("dev-lang/py[b?]", _P, ["b"]), False), (("dev-lang/py[!b=]", _P, []), False),
    ((">=a/b-1.2_rc1", _pkg("a/b-1.2"), []), True), ((">=a/b-1.2_p", _pkg("a/b-1.2"), []), False),
    (("=a/b-1.010", _pkg("a/b-1.01"), []), True), (("dev-lang/py-3.1", _P, []), ValueError),
    (("=dev-lang/py", _P, []), ValueError), ((">=dev-lang/py-3*", _P, []), ValueError),
    (("~dev-lang/py-3.10.2-r1", _P, []), ValueError), (("dev-lang/py[-a?]", _P, []), ValueError),
]

_VERSIONS = ["1", "2", "1.2", "1.20", "1.2.0", "1.02", "1.020", "1.2.3", "1.10", "1.2a", "1.2b",
             "1.2_alpha", "1.2_beta2", "1.2_pre", "1.2_rc1", "1.2_rc10", "1.2_p", "1.2_p1",
             "1.2_rc1_p2", "1.2-r1", "1.2-r10", "1.2.3_rc-r2", "10", "3.10", "3.1"]
_NAMES = ["lib/foo", "lib/foo-bar", "x11/gtk+", "dev/lib2to3"]
_FLAGS = ["a", "b", "ssl", "x86_64"]


def cases(rnd):
    def package(name):
        iuse = rnd.sample(_FLAGS, rnd.randint(0, 3))
        return _pkg(f"{name}-{rnd.choice(_VERSIONS)}", rnd.choice(["0", "1", "3.1"]),
                    rnd.choice(["0", "1", "3.1"]), iuse, [f for f in iuse if rnd.random() < .5])

    def item(flag):
        sign, cond = rnd.choice([("", ""), ("-", ""), ("", "?"), ("!", "?"), ("", "="), ("!", "=")])
        return sign + flag + rnd.choice(["", "", "(+)", "(-)"]) + cond

    out = []
    for i in range(1500):
        name = rnd.choice(_NAMES)
        op = rnd.choice(["", "=", "=", ">=", "<=", ">", "<", "~", "=*"])
        text = name
        if op:
            version = rnd.choice(_VERSIONS)
            if op == "~":
                version = re.sub(r"-r[0-9]+$", "", version)
            if op == "=*":
                version = re.sub(r"-r[0-9]+$", "", version)
            text = f"{op[:2] if op != '=*' else '='}{name}-{version}{'*' if op == '=*' else ''}"
        if rnd.random() < .3:
            text += ":" + rnd.choice(["0", "1", "3.1", "0/1", "3.1=", "=", "*"])
        if rnd.random() < .5:
            flags = rnd.sample(_FLAGS, rnd.randint(1, 3))
            if rnd.random() < .04:
                flags.append(flags[0])   # flag ripetuta
            text += "[" + ",".join(item(f) for f in flags) + "]"
        if i % 12 == 0:
            k = rnd.randrange(len(text))
            text = text[:k] + rnd.choice(["*", "-", "[", ":", "!", " ", ""]) + text[k + 1:]
        pkg = package(name if rnd.random() < .93 else rnd.choice(_NAMES))
        out.append((text, pkg, rnd.sample(_FLAGS, rnd.randint(0, 3))))
    return out
