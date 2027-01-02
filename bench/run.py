"""Esegue i compiti con triumvirato e salva la prima e l'ultima versione di ogni modello.

    python3 bench/run.py [--out CARTELLA] [--tasks a,b] [--config config.toml]

Le prime versioni sono ciascun modello da solo; triumvirato.py è la risposta finale.
Rilanciato sulla stessa cartella salta i compiti già finiti.
"""
import argparse
import importlib.util
import json
import logging
import os
import re
import signal
import sys
import time
import tomllib

BENCH = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(BENCH))

from triumvirato.backends import SHUTDOWN               # noqa: E402
from triumvirato.pipeline import Run                      # noqa: E402
from triumvirato.server import App                        # noqa: E402
from triumvirato.tools import Sandbox                     # noqa: E402

RULES = "Solo libreria standard; il codice deve essere pulito e commentato dove serve."
WITH_TOOLS = f"Scrivi il modulo `solution.py` nella cartella corrente, con la funzione richiesta. {RULES}"
NO_TOOLS = f"Rispondi con il modulo completo in un unico blocco ```python. {RULES}"


class BenchRun(Run):
    """Una Run che tiene il codice di ogni passo di generazione o miglioramento."""

    def work(self, i, *args, **kwargs):
        before = self.spaces.get(i) if self.sandbox else self.answers.get(i)
        super().work(i, *args, **kwargs)
        after = self.spaces.get(i) if self.sandbox else self.answers.get(i)
        if after is not before:
            self.versions.setdefault(i, []).append(self.code(i))

    def code(self, i):
        path = os.path.join(self.spaces[i], "solution.py") if self.sandbox else None
        # Un link simbolico creato dal modello potrebbe puntare fuori dalla copia.
        if path and os.path.isfile(path) and not os.path.islink(path):
            with open(path, errors="replace") as f:
                return f.read()
        blocks = re.findall(r"```(?:python|py)?\n(.*?)```", self.answers[i], flags=re.S)
        return blocks[-1] if blocks else ""


def save(path, text):
    with open(path, "w", errors="backslashreplace") as f:
        f.write(text)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=os.path.join("logs", "bench-" + time.strftime("%Y%m%d-%H%M")))
    p.add_argument("--tasks", help="nomi separati da virgole (default: tutti)")
    p.add_argument("--config", default="config.toml")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    names = a.tasks.split(",") if a.tasks else sorted(
        f[:-3] for f in os.listdir(os.path.join(BENCH, "tasks")) if f.endswith(".py"))
    with open(a.config, "rb") as f:
        cfg = tomllib.load(f)
    out = os.path.abspath(a.out)
    cfg["log_dir"] = out
    if "tools" in cfg:
        # Progetto vuoto: il modello non deve vedere i compiti né i loro riferimenti.
        project = os.path.join(out, "empty-project")
        os.makedirs(project, mode=0o700, exist_ok=True)
        cfg["tools"] = {**cfg["tools"], "project": project, "apply": False}
    os.makedirs(out, mode=0o700, exist_ok=True)
    app = App(cfg)
    try:
        for n, name in enumerate(names, 1):
            folder = os.path.join(out, name)
            if os.path.exists(os.path.join(folder, "trace.json")):
                continue
            spec = importlib.util.spec_from_file_location("t", os.path.join(BENCH, "tasks", name + ".py"))
            task = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(task)
            request = f"{task.PROMPT}\n\n{WITH_TOOLS if 'tools' in cfg else NO_TOOLS}"
            os.makedirs(folder, exist_ok=True)
            logging.info("=== compito %s/%s: %s", n, len(names), name)
            sandbox = Sandbox(cfg["tools"]) if "tools" in cfg else None
            run = BenchRun(app.backends, app.pool, cfg, "", [{"role": "user", "content": request}],
                           None, None, sandbox, app.extra)
            run.versions = {}
            start, final = time.monotonic(), None
            try:
                final = run.execute()
            except Exception:
                # Un compito andato male non deve fermare gli altri: si ripete rilanciando.
                logging.exception("%s: fallito", name)
            finally:
                if sandbox:
                    sandbox.close()
                app.pool.unload()
            for i, versions in run.versions.items():
                model = app.backends[i].name
                save(os.path.join(folder, f"{model}.first.py"), versions[0])
                save(os.path.join(folder, f"{model}.last.py"), versions[-1])
                if run.record and model == run.record.get("winner"):
                    save(os.path.join(folder, "triumvirato.py"), versions[-1])
            if final is None:
                continue   # senza trace.json il compito verrà ripetuto
            if run.record and "winner" in run.record:
                app.log_vote(name, run)
            save(os.path.join(folder, "answer.md"), final)
            save(os.path.join(folder, "seconds"), str(round(time.monotonic() - start)))
            run.dump(os.path.join(folder, "trace.json"))
    finally:
        SHUTDOWN.set()
        app.pool.unload()
        for i in app.extra:
            app.backends[i].stop()
    print(f"\nfatto: python3 {os.path.join(BENCH, 'score.py')} {out}")


if __name__ == "__main__":
    main()
