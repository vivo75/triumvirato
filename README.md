# triumvirato

Un endpoint che fa lavorare tre LLM in sequenza: generano, si controllano a vicenda,
si migliorano e votano la risposta migliore. Solo libreria standard (Python ≥ 3.11).

    cp config.example.toml config.toml   # adattare comandi e porte
    python -m triumvirato config.toml    # http://127.0.0.1:8800

- OpenAI: `POST /v1/chat/completions` — Anthropic: `POST /v1/messages` — `GET /v1/models`
- `TRIUMVIRATO_API_KEY` attiva l'autenticazione (necessaria se si usa `--host` non locale).
- Test: `python -m unittest discover -s tests`

## Sequenza

A genera · B genera, verifica A · C genera, verifica A e B, migliora ·
A verifica B e C, migliora · B verifica C, migliora ·
C migliora con le critiche di A e B · voto.

L'ultimo passo di C pareggia i conti: ogni modello migliora la propria risposta
dopo aver ricevuto le critiche degli altri due.

Un modello viene scaricato solo quando ne serve un altro. Con il voto tra pari sono
8 caricamenti per richiesta, e 19 chiamate ai modelli. Le richieste sono in coda,
una alla volta.

Il "reset del contesto" è implicito: ogni passo è una chiamata nuova, senza storia.
Le risposte altrui sono anonime.

## Voto

Ogni modello dà un voto da 1 (scarso) a 5 (ottimo) a ciascuna delle altre due risposte,
una per chiamata. Vince la media più alta, che con tutti i voti presenti equivale alla
somma. In caso di parità decide `tie_break`. Con `[judge] type = "peers"` ognuno sceglie
invece la migliore tra le altre due (16 chiamate).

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

- Solo testo: niente immagini. I tool inviati dal **client** vengono rifiutati.
- In streaming arrivano keepalive durante il lavoro e il testo tutto insieme alla fine.
- `usage` è sempre 0.
- Il client deve tollerare richieste di molti minuti.
