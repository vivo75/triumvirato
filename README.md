# triumvirato

Un endpoint che fa lavorare tre LLM in sequenza: generano, si controllano a vicenda,
si migliorano e votano la risposta migliore. Solo libreria standard (Python ≥ 3.11).

    cp config.example.toml config.toml   # adattare comandi e porte
    python -m triumvirato config.toml    # http://127.0.0.1:8800

Come servizio utente: `systemctl --user enable --now "$PWD/contrib/triumvirato.service"`
(il file presume il progetto in `~/repo/triumvirato` e ascolta su tutte le interfacce, porta 8080).

- OpenAI: `POST /v1/chat/completions` — Anthropic: `POST /v1/messages` — `GET /v1/models`
- `TRIUMVIRATO_API_KEY` attiva l'autenticazione (necessaria se si usa `--host` non locale).
- Test: `python -m unittest discover -s tests`

## Scelta del modello

Il campo `model` della richiesta decide chi risponde; `GET /v1/models` elenca i nomi.

| `model` | Comportamento |
|---|---|
| il `name` di uno dei tre `[[model]]` | risponde solo quel modello, senza revisioni né voto |
| `triumvirato` o qualsiasi altro nome | la sequenza completa |

Un modello da solo usa i tool interni di `[tools]`, come nella sequenza. Se invece la richiesta
offre **tool del client** (o la storia contiene chiamate e risultati), viene inoltrata al modello:
i tool li esegue il client, triumvirato fa da intermediario e non usa la sandbox.

- Richieste Anthropic verso un modello con `api = "openai"` vengono convertite; il contrario
  non è supportato (un modello `anthropic` accetta solo `/v1/messages`).
- `extra_body` e `phase_body.generate` valgono anche per le richieste inoltrate.

## Memoria

Con `unload_after_request = true` (default) il modello rimasto caricato viene scaricato dopo
`unload_delay` secondi senza richieste (default 3600; 0 = subito). Così un agente, che manda una
richiesta per ogni giro di tool, non lo ricarica ogni volta e conserva la cache del prompt.
Fino ad allora il modello occupa memoria e porta. Con `false` non viene mai scaricato per
inattività. In entrambi i casi se ne carica uno solo alla volta.

## Sequenza

`sequence` nel config sceglie tra due schemi. A, B e C sono i tre `[[model]]` nell'ordine del
file; il voto finale è lo stesso.

```toml
sequence = "rounds"   # oppure "cascade", il default
```

| | `cascade` | `rounds` |
|---|---|---|
| Schema | a turno: chi viene dopo parte dalle versioni già migliorate | a giri: tutti fanno lo stesso passo sugli stessi testi |
| Posizione dei tre modelli | diversa: l'ordine nel config conta | alla pari |
| Chiamate prima del voto | 13 | 12 |
| Caricamenti prima del voto | 6 | 7 |
| Totale per richiesta, voto a punteggi | 22 chiamate, 8 caricamenti | 21 chiamate, 9 caricamenti |
| Totale per richiesta, `peers` | 16 chiamate | 15 chiamate |

I totali non contano il giudice esterno, né i giri di tool dentro un passo.

### `cascade` (default)

```mermaid
flowchart TD
    R(["Richiesta"]) --> G1["A genera"]
    G1 --> G2["B genera"] --> V1["B verifica A"]
    V1 --> G3["C genera"] --> V2["C verifica A e B"] --> M1["C migliora"]
    M1 --> V3["A verifica B e C"] --> M2["A migliora"]
    M2 --> V4["B verifica C"] --> M3["B migliora"]
    M3 --> M4["C migliora con le critiche di A e B"]
    M4 --> S["Voto: A, B e C valutano tutte e tre le risposte"]
    S --> E["Esclusione delle risposte scorrette"]
    E --> D["Duelli con i margini"]
    D --> W(["Risposta vincente"])
    D -.-> L[("logs/votes.jsonl")]
```

L'ultimo passo di C pareggia i conti: ogni modello migliora la propria risposta
dopo aver ricevuto le critiche degli altri due.

### `rounds`

```mermaid
flowchart TD
    R(["Richiesta"])
    subgraph g1 ["1. Tutti generano"]
        GA["A genera"]
        GB["B genera"]
        GC["C genera"]
    end
    subgraph g2 ["2. Ognuno verifica gli originali degli altri due"]
        VA["A verifica B e C"]
        VB["B verifica A e C"]
        VC["C verifica A e B"]
    end
    subgraph g3 ["3. Ognuno migliora la propria risposta"]
        MA["A migliora"]
        MB["B migliora"]
        MC["C migliora"]
    end
    R --> g1 --> g2 --> g3
    g3 --> S["Voto: A, B e C valutano tutte e tre le risposte"]
    S --> E["Esclusione delle risposte scorrette"]
    E --> D["Duelli con i margini"]
    D --> W(["Risposta vincente"])
    D -.-> L[("logs/votes.jsonl")]
```

Chi migliora vede la propria risposta, i due originali degli altri e le due critiche
ricevute. Nessuno vede il miglioramento di un altro.

Il grafico mostra le fasi, non l'ordine delle chiamate: i modelli girano uno alla volta e
l'ordine dentro ogni fase è scelto per caricarli il meno possibile.

### In entrambe

Durante la sequenza un modello viene scaricato solo quando ne serve un altro. Le richieste
sono in coda, una alla volta.

Il "reset del contesto" è implicito: ogni passo è una chiamata nuova, senza storia.
Le risposte altrui sono anonime.

## Voto

Ogni modello valuta ognuna delle tre risposte, **compresa la propria**, una per chiamata:
dice se è corretta e dà un voto da 1 a 20 per criterio
(`[judge] scale`). Il prompt descrive le fasce di
voto e chiede di nominare il difetto dietro ogni punto tolto; nel registro `uniform` segnala
le schede con lo stesso voto a tutti i criteri.

- Codice: concisione, leggibilità (commenti compresi), coerenza, best practices.
- Testo: completezza, chiarezza.

Il punteggio va da 0 a 1, a pesi uguali. Una scheda a cui manca una voce non conta.

- Una risposta detta scorretta da almeno due giudici è esclusa (se lo sono tutte, restano tutte).
- Duelli: il margine è la mediana, tra i giudici, della differenza tra i due punteggi.
  La differenza annulla la severità del giudice, la mediana limita l'auto-voto.
- Vince chi non è battuto, fissando i duelli dal margine più ampio; quello che
  chiuderebbe un ciclo viene scartato. Un duello con margine sotto `tie_margin` (0,02) è pari. In caso di parità decide il giudice esterno, se ha
  valutato tutte le risposte, altrimenti `tie_break`.

Con `[judge] type = "peers"` ognuno sceglie invece la migliore tra le altre due.

I prompt rivolti ai modelli sono in inglese; motivazioni e risposta finale seguono la lingua
della richiesta.

### Giudice esterno

Ogni `[[extra_judge]]` è un comando (prompt su stdin, scheda su stdout) che vota insieme ai
tre, con le stesse regole. `contrib/opencode-judge.sh` usa `opencode` con tutti i permessi
negati, dentro `bwrap`. Richiesta e risposte vengono inviate a un servizio remoto. Se non è
disponibile, il voto procede con i tre modelli.

### Registro

`logs/votes.jsonl` ha una riga per richiesta: modelli e parametri, ogni scheda con il testo
del giudice, esclusioni, margini, duelli scartati e vincitore. `human_choice` è vuoto: si
compila a mano quando la scelta non convince. L'`id` è quello della traccia `logs/<id>.json`.

## Tool

Con la sezione `[tools]` i modelli lavorano su un progetto con `shell` e `write_file`.

- Ogni modello ha la sua copia; chi verifica usa una copia usa e getta dell'autore.
- I comandi girano con `bwrap`: senza rete, con `/usr` in sola lettura e scrittura solo
  nella copia e in `/tmp`. Non ci sono limiti di CPU, memoria o disco sulla copia.
- La risposta contiene il diff del vincitore; il progetto cambia solo con `apply = true`.
- Le dipendenze vanno scaricate prima (`cargo fetch`) e montate con `ro_binds`.
- Servono server con tool calling nativo (`mode = "cli"` non è ammesso).
- Le copie escludono `target`: la prima compilazione di ogni modello parte da zero.

## Limiti

- Solo testo: niente immagini. Nella sequenza completa i tool inviati dal **client** vengono
  rifiutati: funzionano solo con un modello da solo.
- In streaming arrivano keepalive durante il lavoro e il testo tutto insieme alla fine.
- `usage` è 0, tranne che nelle richieste inoltrate.
- Non c'è `/v1/messages/count_tokens`.
- Il client deve tollerare richieste di molti minuti.
