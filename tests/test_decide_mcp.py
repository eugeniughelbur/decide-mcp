"""Offline tests: no key, no network. Run: python3 -m unittest discover tests"""
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import decide_mcp as d  # noqa: E402
import test_it  # noqa: E402

OPTS = ["billing: payments and refunds", "spam"]
GOOGLE = {
    "yes_no": {"type": "noul", "noul": 0.03, "confidence": 0.97},
    "choice": {"type": "choice", "choice": "billing", "probabilities": {"billing": 0.99, "spam": 0.01}, "confidence": 0.99},
    "score": {"type": "score", "score": 1.12, "probabilities": {"0": 0.03, "1": 0.83, "2": 0.14}, "confidence": 0.73},
}


class Requests(unittest.TestCase):
    def test_google_format(self):
        b = d.build_body("google", "Which team?", "choice", OPTS, text="hi", image=("image/png", "QUJD"))
        self.assertEqual(b["questions"]["answer"]["criteria"], {"billing": "payments and refunds", "spam": "spam"})
        self.assertEqual(b["input"][1], {"type": "image", "mime_type": "image/png", "data": "QUJD"})
        self.assertEqual(d.build_body("google", "Q?", "yes_no", [], text="hi")["questions"]["answer"]["type"], "noul")

    def test_vercel_format(self):
        b = d.build_body("vercel", "Q?", "yes_no", [], text="hi")
        self.assertEqual((b["model"], b["questions"][0]["type"]), ("google/gemini-decision-2", "predicate"))

    def test_google_answers(self):
        no = d.read_answer("google", "yes_no", [], {"answers": {"answer": GOOGLE["yes_no"]}})
        self.assertEqual((no["answer"], round(no["confidence"], 2)), ("no", .97))
        self.assertEqual(d.read_answer("google", "choice", OPTS, {"answers": {"answer": GOOGLE["choice"]}})["answer"], "billing")
        s = d.read_answer("google", "score", ["bad", "ok", "great"], {"answers": {"answer": GOOGLE["score"]}})
        self.assertEqual((s["answer"], s["odds"]["ok"]), ("ok", .83))

    def test_bad_input_is_explained(self):
        for args in ({"question": ""}, {"question": "Q?"}, {"question": "Q?", "kind": "choice", "options": ["a"], "text": "x"},
                     {"question": "Q?", "kind": "choice", "options": ["a: 1", "a: 2"], "text": "x"},
                     {"question": "Q?", "text": "x", "kind": "essay"}, {"question": "Q?", "image_path": "a.exe"}):
            with self.assertRaises(d.DecideError):
                d.ask(**args)


class Key(unittest.TestCase):
    def test_saved_file_is_private_and_env_wins(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(d, "CONFIG", Path(t) / "a" / "config.json"), \
                mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(d.DecideError):
                d.load_key()
            d.save_key("google", "saved")
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(d.CONFIG.stat().st_mode), 0o600)
            self.assertEqual(d.load_key(), ("google", "saved"))
            os.environ["AI_GATEWAY_API_KEY"] = "env"
            self.assertEqual(d.load_key(), ("vercel", "env"))

    def test_key_never_shows_in_errors(self):
        err = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b'{"error":{"message":"API key not valid"}}'))
        with mock.patch("urllib.request.urlopen", side_effect=err), self.assertRaises(d.DecideError) as e:
            d.send("google", "SECRET", {})
        self.assertIn("--setup", str(e.exception))
        self.assertNotIn("SECRET", str(e.exception))


class Server(unittest.TestCase):
    def test_real_process_conversation(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "decide", "arguments": {"question": "Q?", "text": "x"}}}]
        env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "AI_GATEWAY_API_KEY")}
        env["DECIDE_MCP_CONFIG"] = str(ROOT / "tests" / "no-such-file.json")
        out = subprocess.run([sys.executable, str(ROOT / "decide_mcp.py")], input="\n".join(map(json.dumps, msgs)) + "\nnot json\n",
                             capture_output=True, text=True, env=env, timeout=30).stdout.splitlines()
        r = [json.loads(x) for x in out]
        self.assertEqual(r[1]["result"]["tools"][0]["name"], "decide")
        self.assertTrue(r[2]["result"]["isError"])
        self.assertIn("--setup", r[2]["result"]["content"][0]["text"])
        self.assertEqual(r[3]["error"]["code"], -32700)

    def test_examples_are_complete(self):
        rows = test_it.load(test_it.EXAMPLES)
        self.assertEqual(len(rows), 40)
        self.assertEqual({r["answer"] for r in rows}, {d.split_option(o)[0] for o in test_it.OPTIONS})


if __name__ == "__main__":
    unittest.main()
