"""All secrets, checkpoints and HTTP responses are synthetic."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_a as app
import credentials as cred


def offline(event, args):
    if event.startswith("socket.") and event != "socket.gethostname":
        raise AssertionError("unexpected network operation")


def cleanup_fixture(temp):
    # Windows can hold a newly created file briefly. Only retry disposable test cleanup.
    for attempt in range(6):
        try:
            temp.cleanup()
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) != 32 or attempt == 5:
                raise
            time.sleep(0.1 * (attempt + 1))


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.addaudithook(offline)
        sys.addaudithook(cred.protect_children)
        cls.runner, cls.budget = app.load_runtime()
        cls.fixture = runpy.run_path(str(app.SOURCE / "tests/test_p201_provider.py"))

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=app.ROOT / "runs", prefix="c0-test-")
        self.addCleanup(cleanup_fixture, temp)
        self.root = Path(temp.name)
        self.enterContext(patch.object(cred, "ROOT", self.root))
        self.enterContext(patch.object(app, "BASE", self.root))
        self.enterContext(patch.object(app, "current_day", return_value=app.DATE))
        self.env = self.root / ".env"
        self.fake = "offline_only_canary"
        self.state = dict(cell=app.CELL, batch=app.PIN, date_valid=True, sealed=False,
                          status="FROZEN", baseline=False, iterations=0, active=False,
                          calls=0, known_tokens=0, reserved_calls=0, unknown=0,
                          guarded_cny=0, blocked=False)

    def status(self, content, *options):
        if content is not None:
            self.env.write_text(content, encoding="utf-8-sig")
        out = io.StringIO()
        with redirect_stdout(out):
            code = app.main(["check-env", *options])
        status = out.getvalue().strip()
        self.assertIn(status, {"MISSING", "PRESENT", "CONFLICT", "INVALID_CONFIGURATION"})
        self.assertEqual(code, 0 if status == "PRESENT" else 2)
        return status

    def test_literal_only(self):
        self.assertEqual(self.status(None), "MISSING")
        row = f"{cred.KEY} = '{self.fake}' # comment"
        self.assertEqual(self.status("IGNORED=$(throw)\nMLE_REC_MODEL=other\n" + row), "PRESENT")
        self.assertNotIn("IGNORED", os.environ)
        self.assertEqual(self.status(row + "\n" + row), "CONFLICT")
        for invalid in ("", "$(throw)", "$OTHER", self.fake + ";echo", '"unterminated'):
            self.assertEqual(self.status(cred.KEY + "=" + invalid), cred.INVALID)
        self.env.write_bytes(b"\xff\xfe")
        self.assertEqual(self.status(None), cred.INVALID)

    def test_no_legacy_fallback(self):
        self.assertEqual(self.status("MLE_REC_API_KEY=" + self.fake), "CONFLICT")
        self.assertEqual(self.status(None, "--key"), "MISSING")
        self.assertEqual(self.status(f"DEEPSEEK_MODEL=other\n{cred.KEY}={self.fake}"), "CONFLICT")
        with patch.dict(os.environ, {"MLE_REC_API_KEY": self.fake}):
            self.assertEqual(self.status(cred.KEY + "=" + self.fake), "CONFLICT")
            self.assertEqual(self.status(None, "--process"), "CONFLICT")

    def test_cleanup_and_child_environment(self):
        from mle_rec import worker_guard, workspace
        self.env.write_text(cred.KEY + "=" + self.fake)
        with self.assertRaises(KeyboardInterrupt):
            with cred.injected():
                for env in (worker_guard.environment(self.root, {"device": "cpu"}), workspace.git_environment()):
                    self.assertNotIn(cred.KEY, env)
                    cred.protect_children("subprocess.Popen", (None, None, None, env))
                for env in (None, {cred.KEY: self.fake}):
                    with self.assertRaises(PermissionError):
                        cred.protect_children("subprocess.Popen", (None, None, None, env))
                raise KeyboardInterrupt
        self.assertNotIn(cred.KEY, os.environ)

    def approval(self, action):
        paid = action != "baseline-only"
        controls = ["isolation", "wall_stop", "rollback_protection"]
        if paid:
            controls += ["baseline", "price_calendar", "provider_terms", "egress", "external_limits"]
        raw = json.dumps(dict(approval_id="a"*32, action=action, price_date=app.DATE, plan_sha256=app.PLAN,
                              checkpoint=self.state, approved=controls)).encode()
        (self.root / "approvals").mkdir(exist_ok=True)
        (self.root / "approvals" / (app.sha256(raw).hexdigest() + ".json")).write_bytes(raw)
        return ["--authorize-live" if paid else "--authorize-baseline", "--approve-batch", app.PIN,
                "--price-date", app.DATE, "--approval-pin", app.sha256(raw).hexdigest()]

    def test_reject_before_credentials(self):
        with patch.object(cred, "credential", side_effect=AssertionError), \
                patch.object(app, "load_runtime", side_effect=AssertionError):
            for action in app.EXECUTE:
                with self.assertRaises(ValueError):
                    app.main([action])

    def test_binding_and_date(self):
        action = "baseline-only"
        args = self.approval(action)
        app.authorize(action, args, self.state)
        for pos in range(len(args)):
            bad = args.copy()
            bad[pos] = "invalid"
            with self.assertRaises(ValueError):
                app.authorize(action, bad, self.state)
        with patch.object(app, "current_day", return_value="2026-12-23"), self.assertRaises(ValueError):
            app.authorize(action, args, self.state)
        with self.assertRaises(ValueError):
            app.authorize(action, args, dict(self.state, status="BASELINE"))

    def test_resume_needs_clean_ledger(self):
        action = "resume-live-a"
        self.state.update(baseline=True, status="RUNNING", calls=1, iterations=1)
        app.authorize(action, self.approval(action), self.state)
        for field, value in (("reserved_calls", 1), ("unknown", 1), ("blocked", True),
                             ("sealed", True), ("baseline", False), ("calls", 15)):
            with patch.dict(self.state, {field: value}), self.assertRaises(ValueError):
                app.authorize(action, self.approval(action), self.state)
        with self.assertRaises(ValueError):
            app.authorize("run-live-a", self.approval("run-live-a"), self.state)

    def test_dispatch_without_starting_study(self):
        self.env.write_text(cred.KEY + "=" + self.fake)

        def fake(root, cell, **kwargs):
            self.assertEqual((root, cell), (app.BATCH, app.CELL))
            self.assertEqual(kwargs["approve_batch"], app.PIN)
            self.assertEqual(kwargs["price_date"], app.DATE)
            self.assertTrue(kwargs["authorize_live"])
            self.assertEqual(kwargs["resume"], self.state["status"] != "FROZEN")
            self.assertEqual(cred.KEY in os.environ, not kwargs["baseline_only"])
            return {"status": "READY"}

        with patch.object(self.runner, "run_cell", side_effect=fake) as dispatch, \
                patch.object(app, "load_runtime", return_value=(self.runner, self.budget)), \
                patch.object(app, "inspect") as inspect:
            for action in ("baseline-only", "run-live-a", "resume-live-a"):
                after = dict(self.state, baseline=True, status="READY")
                inspect.side_effect = [self.state, after]
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(app.main([action, *self.approval(action)]), 0)
                self.assertNotIn(self.fake, output.getvalue())
                self.assertNotIn(cred.KEY, os.environ)
                if action == "baseline-only":
                    self.state.update(baseline=True, status="READY")
                else:
                    self.state.update(calls=1, iterations=1)
            self.assertEqual(dispatch.call_count, 3)

    def test_grant_consumed_even_on_interrupt(self):
        args = ["baseline-only", *self.approval("baseline-only")]
        with patch.object(app, "load_runtime", return_value=(None, None)), \
                patch.object(app, "inspect", return_value=self.state), \
                patch.object(app, "execute", side_effect=KeyboardInterrupt) as execute:
            with self.assertRaises(KeyboardInterrupt):
                app.main(args)
            with self.assertRaises(FileExistsError):
                app.main(args)
            self.assertEqual(execute.call_count, 1)

    def test_controller_to_mock_https(self):
        from mle_rec import deepseek
        self.env.write_text(cred.KEY + "=" + self.fake)
        _, ctx = self.fixture["sample"](self.root)
        ctx["task_specification"]["dataset_name"] = "MovieLens-100K"
        for case in ("ok", "echo", "exception"):
            p = self.fixture["provider"](live=True)
            p.campaign_timeout = 20
            receipt = p.reserve(deepseek.PLAN)
            receipt.update(settlement="RESERVED", reserved_input=82944, reserved_output=4096,
                           currency="CNY", cache_partition=self.budget.cache_partition(app.PIN, "main"))
            reply = self.fixture["NO_OP"] if case == "ok" else dict(status="NO_OP", reason=self.fake)
            payload = json.dumps(self.fixture["response"](reply)).encode()
            with patch.object(deepseek.http.client, "HTTPSConnection") as conn, \
                    cred.injected(), deepseek.authorized():
                client = conn.return_value
                resp = client.getresponse.return_value.__enter__.return_value
                resp.status = 200
                resp.read1.side_effect = [payload, b""]
                resp.getheader.return_value = self.fake
                if case == "exception":
                    client.request.side_effect = OSError(self.fake)
                if case == "ok":
                    self.assertEqual(p.complete(deepseek.PLAN, ctx), reply)
                else:
                    with self.assertRaises(deepseek.ProviderUnavailable) as raised:
                        p.complete(deepseek.PLAN, ctx)
                    self.assertNotIn(self.fake, str(raised.exception))
                self.assertEqual(client.request.call_count, 1)
                method, path, raw, headers = client.request.call_args.args
                self.assertTrue(headers["Authorization"] == "Bearer " + self.fake)
                self.assertEqual((method, path), ("POST", "/chat/completions"))
                self.assertEqual(conn.call_args.args, ("api.deepseek.com",))
                tls = conn.call_args.kwargs["context"]
                self.assertTrue(tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED)
                self.assertNotIn(self.fake, raw.decode() + json.dumps(receipt))
                self.assertNotIn(self.fixture["SENTINEL"], raw.decode() + json.dumps(receipt))
                self.assertEqual(json.loads(raw)["user_id"], receipt["cache_partition"])


if __name__ == "__main__":
    unittest.main()
