"""Tool lato server: copie del progetto e comandi eseguiti in una sandbox bwrap."""
import os
import shutil
import signal
import stat
import subprocess
import tempfile

SPECS = [
    {"name": "shell",
     "description": "Run a bash command in the project folder (sandbox, no network).",
     "parameters": {"type": "object", "required": ["command"],
                    "properties": {"command": {"type": "string"}}}},
    {"name": "write_file",
     "description": "Create or overwrite a project file with the given content.",
     "parameters": {"type": "object", "required": ["path", "content"],
                    "properties": {"path": {"type": "string"}, "content": {"type": "string"}}}},
]

NOTE = """You are working on a copy of the project, in the current folder. You have the shell
and write_file tools, in a sandbox without network access. Inspect the files, make the
requested changes and verify them with suitable commands. Never claim a check you did not
actually run. In your final answer, written in the language of the request, explain what
you did and the result of the checks; the diff is attached automatically."""


class ToolError(Exception):
    pass


def clip(text, limit):
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n[... {len(text) - 2 * half} characters omitted ...]\n{text[-half:]}"


def git_env():
    # Nessuna configurazione dell'utente: niente hook o filtri su file scritti dai modelli.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "triumvirato", "GIT_AUTHOR_EMAIL": "triumvirato@localhost",
            "GIT_COMMITTER_NAME": "triumvirato", "GIT_COMMITTER_EMAIL": "triumvirato@localhost"}


def sanitize(root):
    """Toglie ciò che renderebbe pericoloso leggere la copia fuori dalla sandbox."""
    for path, dirs, files in os.walk(root):
        for name in dirs + files:
            full = os.path.join(path, name)
            mode = os.lstat(full).st_mode
            if name == ".git":
                # Un repository creato dal modello può far eseguire comandi a git.
                if stat.S_ISDIR(mode):
                    os.chmod(full, 0o700)
                    shutil.rmtree(full)
                    dirs.remove(name)
                else:
                    os.unlink(full)
            elif stat.S_ISDIR(mode):
                os.chmod(full, mode | 0o700)
            elif stat.S_ISREG(mode):
                os.chmod(full, mode | 0o600)
            elif not stat.S_ISLNK(mode):
                os.unlink(full)   # fifo, socket


class Sandbox:
    """Area di lavoro di una richiesta: base del progetto più una copia per modello."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.project = os.path.realpath(cfg["project"])
        if not os.path.isdir(self.project):
            raise ToolError(f"progetto inesistente: {self.project}")
        self.ignore = cfg.get("ignore", [".git", "target", "node_modules", "__pycache__"])
        self.root = tempfile.mkdtemp(prefix="triumvirato-", dir=cfg.get("work_dir", "/var/tmp"))
        self.git_dir = os.path.join(self.root, "git")   # mai visibile dalla sandbox
        self.count = 0
        self.base = os.path.join(self.root, "base")
        shutil.copytree(self.project, self.base, symlinks=True,
                        ignore=shutil.ignore_patterns(*self.ignore))
        sanitize(self.base)
        self._git(self.base, "init", "-q")
        with open(os.path.join(self.git_dir, "info", "exclude"), "w") as f:
            f.write("".join(p + "\n" for p in self.ignore))
        self._git(self.base, "add", "-A", "-f")
        self._git(self.base, "commit", "-q", "--allow-empty", "-m", "base")

    def _git(self, work_tree, *args):
        try:
            return subprocess.run(
                ["git", f"--git-dir={self.git_dir}", f"--work-tree={work_tree}",
                 "-c", "core.hooksPath=/dev/null", *args],
                env=git_env(), capture_output=True, check=True, timeout=300).stdout
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            raise ToolError(f"git {args[0]}: {getattr(e, 'stderr', e)}") from e

    def clone(self, source=None):
        self.count += 1
        path = os.path.join(self.root, f"ws{self.count}")
        shutil.copytree(source or self.base, path, symlinks=True)
        return path

    def diff(self, ws):
        sanitize(ws)
        self._git(ws, "read-tree", "HEAD")
        self._git(ws, "add", "-A")
        out = self._git(ws, "diff", "--cached", "--binary", "--no-ext-diff",
                        "--no-textconv", "HEAD")
        return out.decode("utf-8", errors="surrogateescape")

    def apply(self, diff):
        env = {**git_env(), "GIT_CEILING_DIRECTORIES": os.path.dirname(self.project)}
        r = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=self.project,
                           env=env, input=diff.encode("utf-8", errors="surrogateescape"),
                           capture_output=True, timeout=300)
        return None if r.returncode == 0 else r.stderr.decode(errors="replace")

    def argv(self, ws, command):
        a = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
             "--ro-bind", "/usr", "/usr",
             "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
             "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
             "--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache",
             "--ro-bind-try", "/etc/alternatives", "/etc/alternatives",
             "--proc", "/proc", "--dev", "/dev",
             "--size", str(self.cfg.get("tmp_bytes", 2 << 30)), "--tmpfs", "/tmp"]
        for src, dst in self.cfg.get("ro_binds", []):
            a += ["--ro-bind", os.path.expanduser(src), dst]
        env = {"PATH": "/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
               "CARGO_HOME": "/tmp/cargo", "CARGO_NET_OFFLINE": "true", **self.cfg.get("env", {})}
        for k, v in env.items():
            a += ["--setenv", k, v]
        return a + ["--bind", ws, "/work", "--chdir", "/work", "--", *command]

    def run(self, ws, command, stdin=b""):
        timeout = self.cfg.get("timeout", 600)
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as inp:
            inp.write(stdin)
            inp.seek(0)
            proc = subprocess.Popen(self.argv(ws, command), stdin=inp, stdout=out,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            try:
                status = f"exit {proc.wait(timeout)}"
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                status = f"stopped after {timeout}s"
            limit = self.cfg.get("max_output", 8000)
            size = out.seek(0, os.SEEK_END)
            out.seek(0)
            data = out.read(limit)
            if size > limit:
                data = data[:limit // 2] + b"\n[... omitted ...]\n"
                out.seek(size - limit // 2)
                data += out.read()
        return f"{data.decode(errors='replace')}\n[{status}]"

    def call(self, ws, name, args):
        try:
            if name == "shell":
                return self.run(ws, ["bash", "-c", args["command"]])
            if name == "write_file":
                # Scrive dentro la sandbox: un link simbolico non può portare fuori.
                return self.run(ws, ["bash", "-c", 'mkdir -p -- "$(dirname -- "$1")" && cat > "$1"',
                                     "write_file", args["path"]], args["content"].encode())
            return f"unknown tool: {name}"
        except (KeyError, TypeError, AttributeError, ValueError, OSError) as e:
            return f"invalid arguments: {e!r}"

    def close(self):
        try:
            sanitize(self.root)
        finally:
            shutil.rmtree(self.root, ignore_errors=True)
