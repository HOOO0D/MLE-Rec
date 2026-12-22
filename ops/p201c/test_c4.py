"""Offline regression on the fresh candidate. No neutralization of the real validators."""
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[2] / "runs/c4-048e5e66"
SOURCE = BASE / "source"
sys.path[:0] = [str(SOURCE / "src"), str(SOURCE), str(Path(sys.executable).parent / "Lib/site-packages")]


def offline(event, args):
    if event.startswith("socket.") and event != "socket.gethostname":
        raise PermissionError


sys.addaudithook(offline)
from mle_rec import deepseek as ds
from mle_rec.agent import ProviderUnavailable
from mle_rec.live_budget import settle

fixture = runpy.run_path(str(SOURCE / "tests/test_p201_provider.py"))


class Diagnostics(unittest.TestCase):
    def run_case(self, reply, expected, mutate=None, reflection=False):
        with tempfile.TemporaryDirectory(dir=BASE) as tmp:
            _, ctx = fixture["sample"](Path(tmp), reflection=reflection)
            payload = fixture["response"](reply)
            if mutate:
                mutate(payload)
            provider = fixture["provider"]()
            op = ds.REFLECT if reflection else ds.PLAN
            r = provider.reserve(op)
            r.update(settlement="RESERVED", reserved_at="2026-12-22T15:00:00+08:00")
            with ds.simulated(lambda _: payload):
                if expected:
                    with self.assertRaises(ProviderUnavailable) as exc:
                        provider.complete(op, ctx)
                    self.assertEqual(r["failure_code"], expected)
                    self.assertEqual(r["status"], "INVALID_RESPONSE")
                    self.assertNotIn("sensitive_marker", str(exc.exception))
                else:
                    self.assertEqual(provider.complete(op, ctx), reply)
                    self.assertNotIn("failure_code", r)
                with self.assertRaises(ProviderUnavailable):
                    provider.complete(op, ctx)
            self.assertNotIn("_checking", r)
            self.assertNotIn("sensitive_marker", json.dumps(r))
            self.assertNotIn(fixture["SENTINEL"], json.dumps(r))
            self.assertNotIn("reasoning_content", json.dumps(r))
            settle(r)
            self.assertEqual(r["settlement"], "ESTIMATED")
            self.assertEqual(r["priced_tokens"], 20)

    def test_message(self):
        self.run_case("{}", "CHOICES", lambda p: p.update(choices=[]))
        self.run_case("{}", "FINISH_REASON", lambda p: p["choices"][0].update(finish_reason="length"))
        self.run_case("{}", "MESSAGE", lambda p: p["choices"][0]["message"].update(role="system"))
        self.run_case("  ", "EMPTY_CONTENT")

    def test_decode(self):
        self.run_case('{"sensitive_marker":', "CONTENT_JSON")
        self.run_case('{"x":1,"x":2}', "CONTENT_DUPLICATE_KEY")
        self.run_case('["sensitive_marker"]', "CONTENT_NOT_OBJECT")
        self.run_case({"note":"https://sensitive_marker"}, "PUBLIC_TEXT")

    def test_contract(self):
        self.run_case({"status":"sensitive_marker"}, "PROPOSAL_FIELDS")
        self.run_case({"OBSERVED_FACT":[99]}, "REFLECTION_INDEX", reflection=True)
        prop = fixture["proposal"](dict(file="score.json", variable="score",
            value=dict(version="bpr-score-v1", tree=["sum", ["scale", 1, ["mul", "u", "i"]]])))
        self.run_case(prop, "SCORE_SCALE")
        prop["hypothesis"]["evidence_ids"] = ["EV:sensitive_marker"]
        self.run_case(prop, "EVIDENCE_UNKNOWN")
        self.assertEqual(ds._failure_code("CONTRACT", ValueError("sensitive_marker")), "CONTRACT")

    def test_success(self):
        self.run_case(fixture["NO_OP"], None)


if __name__ == "__main__":
    unittest.main()
