# Quanto rende triumvirato rispetto a un modello solo

Dieci compiti di programmazione, con test che i modelli non vedono. La prima versione di ogni
modello è quel modello da solo; `triumvirato` è la versione che vince il voto. Vengono dalla
stessa esecuzione.

```
python3 bench/run.py                      # tutti i compiti, ore; risultati in logs/bench-<data>/
python3 bench/run.py --out CARTELLA       # riprende una prova interrotta
python3 bench/score.py CARTELLA           # punteggi (anche a prova in corso)
```

Usa `config.toml` (tool compresi, su un progetto vuoto). Il servizio può restare attivo, ma non
deve ricevere richieste durante la prova: porte e GPU sono le stesse.

| Compito | Dove si sbaglia di solito |
|---|---|
| `depreduce` | gruppi `\|\|` annidati o svuotati, annidamento profondo |
| `glob` | `**`, file nascosti, classi, tempo con molti `*` |
| `cron` | OR tra giorno del mese e della settimana, anni bisestili |
| `expr` | `-2**2`, divisione verso zero, 5000 parentesi |
| `intervals` | estremi aperti e chiusi, interi enormi |
| `lru` | scadenze ed espulsione insieme, prestazioni |
| `shellsplit` | virgolette, divisione delle espansioni, commenti |
| `semver` | prerelease negli intervalli |
| `editscript` | minimo vero su liste lunghe |
| `mergeorder` | cicli, ordine tra gruppi, 50000 nodi |

## Lettura dei punteggi

- `risolti` (tutti i casi superati) è la misura principale; la percentuale di casi è indicativa,
  perché i casi di errore e quelli di prestazioni pesano in modo diverso tra i compiti.
- Riferimenti e test sono scritti da Claude. Sono controllati sugli esempi calcolati a mano
  (`python3 bench/harness.py bench/tasks/NOME.py`). Se più modelli falliscono lo stesso caso,
  conviene rileggere il testo del compito prima di dare la colpa a loro.
- Una sola esecuzione per compito: differenze di uno o due compiti possono essere caso.
