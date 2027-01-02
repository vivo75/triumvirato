"""score.py CARTELLA_RISULTATI: punteggio di ogni versione, ciascuna in una sandbox bwrap."""
import json
import os
import subprocess
import sys

BENCH = os.path.dirname(os.path.abspath(__file__))


def check(task, candidate):
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--ro-bind", os.path.join(BENCH, "harness.py"), "/harness.py",
            "--ro-bind", os.path.join(BENCH, "tasks", task + ".py"), "/task.py",
            "--ro-bind", os.path.abspath(candidate), "/candidate.py",
            "/usr/bin/python3", "-I", "/harness.py", "/task.py", "/candidate.py"]
    try:
        out = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=600)
        return json.loads(out.stdout.strip().splitlines()[-1])
    except (subprocess.TimeoutExpired, IndexError, ValueError):
        return {"passed": 0, "total": 1, "failures": ["il controllo non è arrivato in fondo"]}


def main(root):
    scores = {}
    for task in sorted(os.listdir(os.path.join(BENCH, "tasks"))):
        task = task.removesuffix(".py")
        folder = os.path.join(root, task)
        if not os.path.exists(os.path.join(folder, "trace.json")):
            continue
        scores[task] = {f[:-3]: check(task, os.path.join(folder, f))
                        for f in sorted(os.listdir(folder)) if f.endswith(".py")}
        print(task, {k: f"{v['passed']}/{v['total']}" for k, v in scores[task].items()}, flush=True)
    with open(os.path.join(root, "scores.json"), "w") as f:
        json.dump(scores, f, ensure_ascii=False, indent=1)
    if not scores:
        return
    names = sorted({k for s in scores.values() for k in s})
    print(f"\n{'versione':32}{'risolti':>8}{'media %':>9}   (su {len(scores)} compiti)")
    for name in names:
        # Una versione mancante vale zero.
        parts = [s[name]["passed"] / s[name]["total"] if name in s else 0 for s in scores.values()]
        print(f"{name:32}{sum(p == 1 for p in parts):>8}{100 * sum(parts) / len(parts):>9.1f}")


if __name__ == "__main__":
    main(sys.argv[1])
