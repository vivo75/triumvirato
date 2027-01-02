import re

FUNC = "split"
PROMPT = r"""Scrivi `split(line: str, env: dict[str, str]) -> list[str]`, che divide una riga in parole
come una shell POSIX (senza globbing, senza operatori: `| & ; < > ( ) *` sono caratteri normali).
Non usare `shlex` né avviare programmi.

- Spazio, tab e newline non quotati separano le parole.
- `'...'`: tutto letterale. `"..."`: espande le variabili; "\" quota solo `$`, backtick, `"`, "\"
  e il newline (che sparisce insieme alla "\"), altrimenti resta letterale.
- Fuori dalle virgolette "\" quota il carattere seguente; "\" seguita da newline sparisce.
- `$NOME` e `${NOME}`, con NOME `[A-Za-z_][A-Za-z0-9_]*`; variabile non definita = vuota. Un `$`
  non seguito da "{" o dall'inizio di un nome è letterale. Non esistono
  parametri speciali: in `$$`, `$1`, `$?` o `$'` il `$` è letterale. Il backtick è un carattere normale.
- Il risultato di un'espansione non quotata si divide su spazi, tab e newline (e non si
  reinterpreta); se è vuoto e non c'è altro, non produce parole. `""` produce una parola vuota.
- `#` non quotato all'inizio di un token (inizio riga o dopo spazi non quotati, anche se poi
  espansioni vuote non producono nulla) avvia un commento fino a fine riga: in `$vuota#x` non lo fa.

Errori (`ValueError`): virgolette non chiuse, "\" finale, `${` senza un nome valido seguito da "}"."""

_NAME = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")


def reference(line, env):
    words, word, i, n = [], None, 0, len(line)
    start = True   # siamo all'inizio di un token

    def end():
        nonlocal word
        if word is not None:
            words.append(word)
            word = None

    def add(s):
        nonlocal word
        word = (word or "") + s

    def expand():
        nonlocal i
        m = _NAME.match(line, i)
        if m:
            i = m.end()
            return env.get(m[1] or m[2], "")
        if line.startswith("${", i):
            raise ValueError("${")
        i += 1
        return None

    while i < n:
        c = line[i]
        if c in " \t\n":
            end()
            start = True
            i += 1
            continue
        if c == "#" and start:
            j = line.find("\n", i)
            i = n if j < 0 else j
            continue
        if not line.startswith("\\\n", i):
            start = False
        if c == "\\":
            if i + 1 >= n:
                raise ValueError("\\")
            if line[i + 1] != "\n":
                add(line[i + 1])
            i += 2
        elif c == "'":
            j = line.find("'", i + 1)
            if j < 0:
                raise ValueError("'")
            add(line[i + 1:j])
            i = j + 1
        elif c == '"':
            add("")
            i += 1
            while True:
                if i >= n:
                    raise ValueError('"')
                d = line[i]
                if d == '"':
                    i += 1
                    break
                if d == "\\" and i + 1 < n and line[i + 1] in '$`"\\\n':
                    if line[i + 1] != "\n":
                        add(line[i + 1])
                    i += 2
                elif d == "$":
                    v = expand()
                    add("$" if v is None else v)
                else:
                    add(d)
                    i += 1
        elif c == "$":
            v = expand()
            if v is None:
                add("$")
                continue
            for k, part in enumerate(re.split(r"[ \t\n]+", v)):
                if k:
                    end()
                if part:
                    add(part)
        else:
            add(c)
            i += 1
    end()
    return words


EXAMPLES = [
    (("a  'b c' \"d\"", {}), ["a", "b c", "d"]), (("$x", {"x": " p q "}), ["p", "q"]),
    (("a$x", {"x": " p"}), ["a", "p"]), (('"$x"', {"x": " p "}), [" p "]),
    (("$none", {}), []), (('""$none', {}), [""]), (("a#b #c\nd", {}), ["a#b", "d"]), (("$none#x", {}), ["#x"]),
    (('"\\a\\$"', {}), ["\\a$"]), (("$ $1 ${x}y", {"x": "z"}), ["$", "$1", "zy"]),
    (("a\\\nb", {}), ["ab"]), (("'a", {}), ValueError), (("a\\", {}), ValueError),
    (("${1}", {}), ValueError), (('"${a"', {}), ValueError),
]

ENV = {"a": "x y", "b": "", "c": " lead", "d": "trail ", "e": "'q' \"r\" $a #h", "_f": "z"}


def cases(rnd):
    atoms = ["p", "q", " ", " ", "\t", "\n", "'", '"', "\\", "#", "$a", "$b", "${c}", "$d", "$e",
             "${_f}", "$nn", "$", "*", ";"]
    out = [("".join(rnd.choice(atoms) for _ in range(rnd.randint(0, 9))), ENV) for _ in range(600)]
    out += [(s, ENV) for s in ("${", "${}", "${a", "${a b}", "x${-}")]
    return out
