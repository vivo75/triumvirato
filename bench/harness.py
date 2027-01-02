"""harness.py COMPITO [CANDIDATO]: confronta il candidato con il riferimento del compito.

Va eseguito in una sandbox (vedi score.py): il candidato è codice non fidato.
Senza candidato controlla solo il riferimento sugli esempi calcolati a mano.
"""
import copy
import importlib.util
import json
import random
import resource
import signal
import sys
import types

spec = importlib.util.spec_from_file_location("bench_task", sys.argv[1])
task = importlib.util.module_from_spec(spec)
spec.loader.exec_module(task)


class Timeout(BaseException):
    pass


def alarm(*_):
    raise Timeout


def norm(x):
    """Tuple come liste; il tipo conta (True non è 1)."""
    if isinstance(x, (list, tuple)):
        return [norm(v) for v in x]
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items()}
    return (type(x).__name__, x)


def expected_of(args):
    try:
        return task.reference(*copy.deepcopy(args))
    except ValueError:
        return ValueError


examples = []
for args, want in task.EXAMPLES:
    got = expected_of(args)
    assert norm(got) == norm(want) if want is not ValueError else got is ValueError, (args, want, got)
    examples.append((args, got))
cases = examples + [(a, expected_of(a)) for a in task.cases(random.Random(7))]
if len(sys.argv) < 3:
    print(json.dumps({"total": len(cases), "invalid": sum(w is ValueError for _, w in cases)}))
    sys.exit()

resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
signal.signal(signal.SIGALRM, alarm)
passed, failures, timeouts = 0, [], 0
try:
    module = sys.modules["solution"] = types.ModuleType("solution")
    signal.alarm(10)
    exec(compile(open(sys.argv[2]).read(), "solution.py", "exec"), module.__dict__)
    signal.alarm(0)
    function = getattr(module, task.FUNC)
except BaseException as e:
    function, failures = None, [f"caricamento: {type(e).__name__}: {e}"[:200]]
for args, want in cases if function else []:
    if timeouts >= 5:
        break
    call = copy.deepcopy(args)
    try:
        signal.alarm(5)
        try:
            got = function(*call)
        finally:
            signal.alarm(0)
        if want is ValueError:
            ok = False
        elif hasattr(task, "verify"):
            ok = task.verify(copy.deepcopy(args), want, got)
        else:
            ok = norm(got) == norm(want)
        shown = repr(got)
    except Timeout:
        timeouts += 1
        ok, shown = False, "tempo scaduto"
    except BaseException as e:
        ok, shown = want is ValueError and isinstance(e, ValueError), type(e).__name__
    passed += ok
    if not ok and len(failures) < 5:
        want_text = "ValueError" if want is ValueError else repr(want)
        failures.append(f"{repr(args)[:150]} atteso {want_text[:60]} ottenuto {shown[:60]}")
print("\n" + json.dumps({"passed": passed, "total": len(cases), "failures": failures}))
