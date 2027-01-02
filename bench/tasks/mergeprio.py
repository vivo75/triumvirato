import heapq

FUNC = "merge_order"
PROMPT = """Scrivi `merge_order(packages: dict) -> list[str]`: l'ordine di installazione quando le
dipendenze hanno priorità diverse. `packages[p]` è un dizionario con le chiavi facoltative
"build", "run" e "post": elenchi di pacchetti da cui p dipende. Anche i nomi che compaiono solo
negli elenchi sono pacchetti. Le dipendenze di un pacchetto da sé stesso e i duplicati si ignorano.

L'ordine è definito così, ed è unico. `ordina(insieme, tipi)`, con all'inizio tutti i pacchetti e
i tipi ["build", "run", "post"]:
1. considera solo gli archi dei tipi in `tipi` tra pacchetti dell'insieme;
2. calcola le componenti fortemente connesse di questo grafo;
3. emette le componenti una alla volta: è disponibile una componente i cui pacchetti dipendono
   solo da componenti già emesse (o da sé stessa); tra le disponibili si sceglie quella che
   contiene il nome alfabeticamente più piccolo;
4. una componente di un solo pacchetto si emette così com'è. Una componente più grande è un ciclo:
   si emette nell'ordine `ordina(componente, tipi senza l'ultimo)`, cioè rinunciando prima agli
   archi "post" e, se il ciclo resta, anche a quelli "run";
5. se resta un ciclo con i soli archi "build" non esiste un ordine: `ValueError`.

Deve gestire catene e cicli di 50000 pacchetti in pochi secondi."""

KINDS = ("build", "run", "post")


def _components(nodes, edges):
    """Tarjan iterativo: indice di componente per nodo e componenti."""
    index, low, stack, on, comp, comps = {}, {}, [], set(), {}, []
    for root in nodes:
        if root in index:
            continue
        index[root] = low[root] = len(index)
        stack.append(root)
        on.add(root)
        work = [(root, iter(edges[root]))]
        while work:
            node, it = work[-1]
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = len(index)
                    stack.append(nxt)
                    on.add(nxt)
                    work.append((nxt, iter(edges[nxt])))
                    break
                if nxt in on:
                    low[node] = min(low[node], index[nxt])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    group = []
                    while True:
                        x = stack.pop()
                        on.discard(x)
                        comp[x] = len(comps)
                        group.append(x)
                        if x == node:
                            break
                    comps.append(group)
    return comp, comps


def reference(packages):
    graph = {p: {k: set(d.get(k, ())) - {p} for k in KINDS} for p, d in packages.items()}
    for d in list(graph.values()):
        for names in d.values():
            for n in names:
                graph.setdefault(n, {k: set() for k in KINDS})

    def order(nodes, kinds):
        edges = {n: {d for k in kinds for d in graph[n][k] if d in nodes} for n in nodes}
        comp, comps = _components(nodes, edges)
        waiting = [set() for _ in comps]
        users = [set() for _ in comps]
        for n, ds in edges.items():
            for d in ds:
                if comp[d] != comp[n]:
                    waiting[comp[n]].add(comp[d])
                    users[comp[d]].add(comp[n])
        first = [min(c) for c in comps]
        heap = [(first[i], i) for i in range(len(comps)) if not waiting[i]]
        heapq.heapify(heap)
        out = []
        while heap:
            _, i = heapq.heappop(heap)
            if len(comps[i]) == 1:
                out += comps[i]
            elif len(kinds) == 1:
                raise ValueError("ciclo di compilazione")
            else:
                out += order(set(comps[i]), kinds[:-1])
            for u in users[i]:
                waiting[u].discard(i)
                if not waiting[u]:
                    heapq.heappush(heap, (first[u], u))
        return out

    return order(set(graph), KINDS)


EXAMPLES = [
    (({},), []), (({"a": {"build": ["b"]}},), ["b", "a"]),
    (({"a": {"post": ["b"]}},), ["b", "a"]),
    (({"a": {"post": ["b"]}, "b": {"run": ["a"]}},), ["a", "b"]),
    (({"a": {"run": ["b"]}, "b": {"build": ["a"]}},), ["a", "b"]),
    (({"a": {"build": ["b"]}, "b": {"build": ["a"]}},), ValueError),
    (({"a": {"build": ["a"]}},), ["a"]),
    (({"c": {"run": ["d"]}, "d": {"run": ["c"]}, "a": {"build": ["c"]}, "b": {}},),
     ["b", "c", "d", "a"]),
    (({"a": {"post": ["z"]}, "z": {"run": ["y"]}, "y": {"run": ["z"], "build": ["a"]}},),
     ["a", "y", "z"]),
]


def cases(rnd):
    out = []
    for _ in range(450):
        names = rnd.sample("abcdefghij", rnd.randint(2, 8))
        acyclic = rnd.random() < .7   # "build" solo verso nomi precedenti: di rado impossibile
        packages = {}
        for i, n in enumerate(names):
            if rnd.random() < .15:
                continue
            packages[n] = {}
            for kind in KINDS:
                pool = names[:i] if kind == "build" and acyclic else names
                chosen = [rnd.choice(pool) for _ in range(rnd.choice([0, 0, 1, 1, 2]))] if pool else []
                if chosen:
                    packages[n][kind] = chosen
        out.append((packages,))
    n = 50000
    name = lambda i: f"p{i % n:05}"
    out.append(({name(i): {"build": [name(i + 1)]} for i in range(n - 1)},))
    out.append(({name(i): {"run": [name(i + 1)]} for i in range(n)},))
    out.append(({name(i): {"build" if i < n - 1 else "post": [name(i + 1)]} for i in range(n)},))
    return out
