import heapq

FUNC = "merge_order"
PROMPT = """Scrivi `merge_order(deps: dict[str, list[str]]) -> list[list[str]]`: l'ordine di
installazione di pacchetti, dove `deps[p]` elenca ciò che va installato prima di p. Anche i nomi
che compaiono solo nelle liste sono pacchetti.

Ogni passo del risultato è un gruppo: un singolo pacchetto, oppure tutti i pacchetti di un ciclo di
dipendenze (una componente fortemente connessa), con i nomi in ordine alfabetico. Un gruppo si può
emettere quando tutte le sue dipendenze esterne al gruppo sono già emesse; tra i gruppi
disponibili si emette sempre quello con il nome alfabeticamente più piccolo. Duplicati nelle liste
e dipendenze di un pacchetto da sé stesso non cambiano nulla.

Deve gestire catene e cicli di 50000 pacchetti in pochi secondi."""


def reference(deps):
    graph = {k: set(v) - {k} for k, v in deps.items()}
    for v in list(graph.values()):
        for d in v:
            graph.setdefault(d, set())
    # Tarjan iterativo
    index, low, stack, on, comp, comps = {}, {}, [], set(), {}, []
    for root in graph:
        if root in index:
            continue
        work = [(root, iter(graph[root]))]
        index[root] = low[root] = len(index)
        stack.append(root)
        on.add(root)
        while work:
            node, it = work[-1]
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = len(index)
                    stack.append(nxt)
                    on.add(nxt)
                    work.append((nxt, iter(graph[nxt])))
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
                    comps.append(sorted(group))
    waiting = [set() for _ in comps]
    users = [set() for _ in comps]
    for node, ds in graph.items():
        for d in ds:
            if comp[d] != comp[node]:
                waiting[comp[node]].add(comp[d])
                users[comp[d]].add(comp[node])
    heap = [(g[0], i) for i, g in enumerate(comps) if not waiting[i]]
    heapq.heapify(heap)
    out = []
    while heap:
        _, i = heapq.heappop(heap)
        out.append(comps[i])
        for u in users[i]:
            waiting[u].discard(i)
            if not waiting[u]:
                heapq.heappush(heap, (comps[u][0], u))
    return out


EXAMPLES = [
    (({},), []), (({"b": ["a"]},), [["a"], ["b"]]), (({"a": ["a", "a"]},), [["a"]]),
    (({"a": ["z"], "b": []},), [["b"], ["z"], ["a"]]),
    (({"c": ["b"], "b": ["c"], "a": ["c"], "d": []},), [["b", "c"], ["a"], ["d"]]),
    (({"x": ["y"], "y": ["x", "w"], "a": []},), [["a"], ["w"], ["x", "y"]]),
]


def cases(rnd):
    out = []
    for _ in range(400):
        names = rnd.sample("abcdefghij", rnd.randint(1, 8))
        out.append(({n: [rnd.choice(names) for _ in range(rnd.choice([0, 0, 1, 1, 2, 3]))]
                     for n in names if rnd.random() < .8},))
    n = 50000
    out.append(({f"p{i:05}": [f"p{i + 1:05}"] for i in range(n)},))
    out.append(({f"p{i:05}": [f"p{(i + 1) % n:05}"] for i in range(n)},))
    return out
