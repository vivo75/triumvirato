import datetime as dt
import re

FUNC = "next_run"
PROMPT = """Scrivi `next_run(expr: str, after: str) -> str`: il primo istante strettamente successivo
ad `after` (formato "YYYY-MM-DDTHH:MM", anni dal 2000 al 2090) che soddisfa l'espressione cron
`expr`, nello stesso formato. I limiti sugli anni riguardano `after`: il risultato può cadere anche
dopo il 2090.

`expr` ha cinque campi separati da uno o più spazi: minuto (0-59), ora (0-23), giorno del mese (1-31),
mese (1-12), giorno della settimana (0-7, dove 0 e 7 sono domenica). Ogni campo è una lista
separata da virgole di elementi: `*`, `a`, `a-b`, `*/n`, `a-b/n` (a, a+n, ... fino a b).
Regola dei giorni: se né il campo giorno del mese né quello della settimana iniziano con "*", un
giorno va bene se soddisfa uno dei due; altrimenti deve soddisfarli entrambi.

Errori (`ValueError`): numero di campi sbagliato, sintassi diversa (anche `a/n`), valori fuori
intervallo, a > b, n = 0, oppure nessun istante valido nei 40 anni successivi."""

RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]


def _field(text, lo, hi):
    out = set()
    for item in text.split(","):
        m = re.fullmatch(r"(?:(\*)|([0-9]+)(-([0-9]+))?)(/([0-9]+))?", item)
        if not m:
            raise ValueError(item)
        star, a, dash, b, slash, n = m.groups()
        if slash and not (star or dash):
            raise ValueError(item)
        a, b = (lo, hi) if star else (int(a), int(b if dash else a))
        n = int(n) if slash else 1
        if not (lo <= a <= b <= hi) or n == 0:
            raise ValueError(item)
        out.update(range(a, b + 1, n))
    return out


def reference(expr, after):
    f = expr.split()
    if len(f) != 5:
        raise ValueError(expr)
    mins, hours, dom, months, dow = (_field(t, *r) for t, r in zip(f, RANGES))
    dow = {d % 7 for d in dow}
    either = not f[2].startswith("*") and not f[4].startswith("*")
    start = dt.datetime.strptime(after, "%Y-%m-%dT%H:%M") + dt.timedelta(minutes=1)
    day = start.date()
    for _ in range(40 * 366):
        a, b = day.day in dom, day.isoweekday() % 7 in dow
        if day.month in months and ((a or b) if either else (a and b)):
            for h in sorted(hours):
                for m in sorted(mins):
                    t = dt.datetime(day.year, day.month, day.day, h, m)
                    if t >= start:
                        return t.strftime("%Y-%m-%dT%H:%M")
        day += dt.timedelta(days=1)
    raise ValueError("mai")


EXAMPLES = [
    (("0  12 * * *", "2027-01-01T00:00"), "2027-01-01T12:00"),
    (("* * * * *", "2026-12-31T23:59"), "2027-01-01T00:00"),
    (("0 0 29 2 *", "2027-01-01T00:00"), "2028-02-29T00:00"),
    (("0 0 13 * 5", "2027-01-01T00:00"), "2027-01-08T00:00"),
    (("0 0 * * 7", "2027-01-01T00:00"), "2027-01-03T00:00"),
    (("*/15 9-17/4 * * *", "2027-01-01T09:45"), "2027-01-01T13:00"),
    (("0 0 30 2 *", "2027-01-01T00:00"), ValueError),
    (("5/2 * * * *", "2027-01-01T00:00"), ValueError),
    (("60 * * * *", "2027-01-01T00:00"), ValueError),
]


def cases(rnd):
    def field(lo, hi):
        def item():
            a, b = sorted((rnd.randint(lo, hi), rnd.randint(lo, hi)))
            return rnd.choice(["*", str(a), str(a), f"{a}-{b}", f"*/{rnd.randint(1, 9)}",
                               f"{a}-{b}/{rnd.randint(1, 9)}"])
        return ",".join(item() for _ in range(rnd.choice([1, 1, 1, 2, 3])))

    out = []
    for _ in range(250):
        f = [field(*r) for r in RANGES]
        for i in (2, 3, 4):
            if rnd.random() < .4:
                f[i] = "*"
        if rnd.random() < .08:
            f[rnd.randrange(5)] = rnd.choice(["", "5/3", "9-1", "*/0", "99", "a", "1-", "-1", "1,,2"])
        after = (f"{rnd.randint(2000, 2090)}-{rnd.randint(1, 12):02}-{rnd.randint(1, 28):02}"
                 f"T{rnd.randint(0, 23):02}:{rnd.randint(0, 59):02}")
        out.append((" ".join(f), after))
    return out
