import json
import os
import shutil
import tempfile
import unittest

from tests.test_pipeline import PipelineTest
from triumvirato.tools import Sandbox


@unittest.skipUnless(shutil.which("bwrap") and shutil.which("git"), "servono bwrap e git")
class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = os.path.join(self.tmp.name, "p")
        os.makedirs(os.path.join(self.project, "src"))
        self.write("Cargo.toml", '[package]\nname="t"\nversion="0.1.0"\nedition="2021"\n')
        self.write("src/main.rs", 'fn main(){println!("x");}\n')
        self.secret = os.path.join(self.tmp.name, "segreto")
        with open(self.secret, "w") as f:
            f.write("originale")
        self.box = Sandbox({"project": self.project, "work_dir": self.tmp.name})
        self.ws = self.box.clone()

    def tearDown(self):
        self.box.close()
        self.tmp.cleanup()

    def write(self, name, text):
        with open(os.path.join(self.project, name), "w") as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.project, name)) as f:
            return f.read()

    def sh(self, command):
        return self.box.call(self.ws, "shell", {"command": command})

    @unittest.skipUnless(shutil.which("cargo"), "serve cargo")
    def test_cargo_fmt_diff_apply(self):
        self.assertIn("[exit 0]", self.sh("cargo fmt"))
        diff = self.box.diff(self.ws)
        self.assertIn('+    println!("x");', diff)
        self.assertNotIn("println!(\"x\");\n}", self.read("src/main.rs"))
        self.assertIsNone(self.box.apply(diff))
        self.assertIn("fn main() {\n", self.read("src/main.rs"))

    def test_isolation(self):
        self.assertNotIn("originale", self.sh(f"cat {self.secret}"))
        self.sh(f"ln -s {self.secret} link")
        self.box.call(self.ws, "write_file", {"path": "link", "content": "violato"})
        with open(self.secret) as f:
            self.assertEqual(f.read(), "originale")

    def test_write_file_and_hostile_files(self):
        self.box.call(self.ws, "write_file", {"path": "a/b.txt", "content": "ciao\n"})
        self.sh("git init -q sub 2>/dev/null; mkfifo pipe; chmod 000 a/b.txt")
        diff = self.box.diff(self.ws)
        self.assertIn("+ciao", diff)
        self.assertFalse(os.path.exists(os.path.join(self.ws, "sub", ".git")))

    def test_bad_arguments(self):
        self.assertIn("invalid arguments", self.box.call(self.ws, "shell", None))


@unittest.skipUnless(shutil.which("bwrap") and shutil.which("git"), "servono bwrap e git")
class ToolPipelineTest(PipelineTest):
    # Riusa l'impianto di PipelineTest con un progetto e i tool attivi.
    def setUp(self):
        super().setUp()
        self.project = tempfile.TemporaryDirectory()
        self.app.cfg["tools"] = {"project": self.project.name, "work_dir": self.tmp.name}

    def tearDown(self):
        super().tearDown()
        self.project.cleanup()

    def content(self, **extra):
        r = json.loads(self.post("/v1/chat/completions", **extra))
        return r["choices"][0]["message"]["content"]

    def test_openai_sequence(self):
        out = self.content()
        # B ha scritto una volta generando e una migliorando, solo nella propria copia.
        self.assertIn("non applicato", out)
        self.assertIn("+B\n+B\n", out)
        self.assertNotIn("+A", out)
        self.assertEqual(os.listdir(self.project.name), [])
        self.assertEqual([f for f in os.listdir(self.tmp.name) if f.startswith("triumvirato-")], [])

    def test_apply(self):
        self.app.cfg["tools"]["apply"] = True
        self.assertIn("Diff applicato", self.content())
        with open(os.path.join(self.project.name, "modifiche.txt")) as f:
            self.assertEqual(f.read(), "B\nB\n")

    # Casi che non dipendono dai tool, o da backend CLI.
    test_cli_backend = test_anthropic_stream = test_openai_stream = None
    test_peers_voting = test_one_model_broken = test_tools_rejected = None
    test_scores = test_every_model_gets_both_critiques = test_phase_body = None
    test_extra_judge = None


del PipelineTest
