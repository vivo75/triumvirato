FUNC = "simulate"
PROMPT = """Scrivi `simulate(capacity: int, ops: list) -> list`, che simula una cache LRU con scadenza.

Ogni operazione è una lista: `["set", t, key, value, ttl]`, `["get", t, key]` oppure `["len", t]`.
I tempi `t` sono interi non decrescenti. `ttl` è un intero positivo, oppure None (non scade mai).
Una voce impostata al tempo t con ttl è scaduta da t+ttl compreso; le voci scadute non contano e
non occupano posto.
- set: se la chiave c'è (non scaduta) ne aggiorna valore e scadenza; altrimenti, se la cache è
  piena, elimina la voce usata meno di recente tra quelle non scadute. La chiave diventa la più
  recente. Con capacity 0 non si memorizza nulla.
- get: dà il valore, o None se manca o è scaduta; se trova la chiave la rende la più recente e non
  cambia la scadenza.
- len: numero di voci non scadute; non cambia l'ordine.
Il risultato è la lista delle risposte di get e len, in ordine.

Errori (`ValueError`): capacity negativa, ttl non positivo, tempo che torna indietro, operazione
sconosciuta. Deve gestire 200000 operazioni con capacity 50000 in pochi secondi."""

import heapq
from collections import OrderedDict


def reference(capacity, ops):
    if capacity < 0:
        raise ValueError(capacity)
    data, heap, out, now = OrderedDict(), [], [], None
    for op in ops:
        name, t = op[0], op[1]
        if name not in ("set", "get", "len") or (now is not None and t < now):
            raise ValueError(op)
        now = t
        while heap and heap[0][0] <= t:
            exp, key = heapq.heappop(heap)
            if key in data and data[key][1] == exp:
                del data[key]
        if name == "len":
            out.append(len(data))
        elif name == "get":
            key = op[2]
            if key in data:
                data.move_to_end(key)
                out.append(data[key][0])
            else:
                out.append(None)
        else:
            _, _, key, value, ttl = op
            if ttl is not None and ttl <= 0:
                raise ValueError(ttl)
            if not capacity:
                continue
            if key not in data and len(data) >= capacity:
                data.popitem(last=False)
            exp = None if ttl is None else t + ttl
            data[key] = (value, exp)
            data.move_to_end(key)
            if exp is not None:
                heapq.heappush(heap, (exp, key))
    return out


EXAMPLES = [
    ((1, [["set", 0, "a", 1, 2], ["get", 1, "a"], ["get", 2, "a"]]), [1, None]),
    ((2, [["set", 0, "a", 1, None], ["set", 0, "b", 2, 1], ["set", 5, "c", 3, None],
          ["get", 5, "a"], ["len", 5]]), [1, 2]),
    ((2, [["set", 0, "a", 1, None], ["set", 0, "b", 2, None], ["get", 0, "a"],
          ["set", 0, "c", 3, None], ["get", 0, "b"], ["get", 0, "a"]]), [1, None, 1]),
    ((1, [["set", 0, "a", 1, 5], ["set", 1, "a", 2, None], ["get", 9, "a"]]), [2]),
    ((0, [["set", 0, "a", 1, None], ["len", 0]]), [0]),
    ((1, [["len", 2], ["len", 1]]), ValueError),
    ((-1, []), ValueError),
    ((1, [["set", 0, "a", 1, 0]]), ValueError),
]


def cases(rnd):
    def seq(n, keys):
        t, ops = 0, []
        for _ in range(n):
            t += rnd.choice([0, 0, 1, 1, 3])
            k, key = rnd.random(), rnd.choice(keys)
            if k < .5:
                ops.append(["set", t, key, rnd.randint(0, 99), rnd.choice([None, 1, 2, 3, 8])])
            elif k < .85:
                ops.append(["get", t, key])
            else:
                ops.append(["len", t])
        return ops

    out = [(rnd.randint(0, 3), seq(rnd.randint(1, 30), "abcde")) for _ in range(400)]
    big = [["set", 0, f"k{i}", i, None] for i in range(50000)]
    big += [["set", 1, f"n{i}", i, 5] for i in range(50000)]
    big += [["len", 1] for _ in range(100000)]
    out.append((50000, big))
    return out
