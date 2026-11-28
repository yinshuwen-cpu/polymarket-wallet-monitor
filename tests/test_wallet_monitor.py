import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

import wallet_monitor as monitor


def trade(tx, amount, **changes):
    row = {
        "proxy_wallet": monitor.WALLET,
        "type": "TRADE",
        "side": "BUY",
        "timestamp": 200,
        "transaction_hash": tx,
        "condition_id": "0xabc",
        "token_id": "1",
        "size": "1",
        "price": "1",
        "usdc_size": amount,
        "event_slug": "match-example",
        "outcome": "Home",
        "title": "Home vs. Away",
    }
    row.update(changes)
    return row


def page(rows, cursor=None):
    return {"data": rows, "pagination": {"next_cursor": cursor, "has_more": bool(cursor)}}


class WalletMonitorTest(unittest.TestCase):
    def test_fetches_every_page_and_uses_exact_window(self):
        source = Mock(side_effect=[
            page([trade("a", 1, timestamp=100)], "next"),
            page([trade("b", 2, timestamp=299), trade("c", 3, timestamp=300)]),
        ])

        rows = monitor.fetch_trades(source, monitor.WALLET, 100, 300)

        self.assertEqual([row["transaction_hash"] for row in rows], ["a", "b"])
        self.assertEqual(source.call_args_list[0].args[1]["start"], 100)
        self.assertEqual(source.call_args_list[1].args[1]["cursor"], "next")

    def test_incomplete_pagination_fails(self):
        source = Mock(return_value={"data": [], "pagination": {"has_more": True, "next_cursor": None}})

        with self.assertRaisesRegex(ValueError, "no cursor"):
            monitor.fetch_trades(source, monitor.WALLET, 100, 300)

    def test_aggregates_all_markets_with_strict_threshold_and_deduplicates(self):
        first = trade("a", "6000")
        rows = [
            first,
            first,
            trade("b", "4000"),
            trade("c", "90000", side="SELL"),
            trade("d", "12000", condition_id="0xother", token_id="2", outcome="Away"),
        ]

        self.assertEqual([match["key"] for match in monitor.find_matches(rows)], ["0xother:2"])
        matches = monitor.find_matches(rows + [trade("e", "0.01")])
        self.assertEqual(len(matches), 2)
        self.assertEqual(matches[1]["amount"], Decimal("10000.01"))
        self.assertEqual(matches[1]["fills"], 3)

    def test_email_has_both_recipients(self):
        smtp = Mock()
        smtp.send_message.return_value = {}
        smtp_context = Mock()
        smtp_context.__enter__ = Mock(return_value=smtp)
        smtp_context.__exit__ = Mock(return_value=False)
        with patch.dict("os.environ", {
            "SMTP_HOST": "smtp.qq.com",
            "SMTP_USER": "sender@qq.com",
            "SMTP_PASSWORD": "authorization-code",
            "ALERT_RECIPIENTS": "first@qq.com, second@qq.com",
        }, clear=True), patch.object(monitor.smtplib, "SMTP_SSL", return_value=smtp_context):
            monitor.smtp_sender()("subject", "body")

        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], "first@qq.com, second@qq.com")

    def test_blank_optional_smtp_secrets_use_qq_defaults(self):
        smtp = Mock()
        smtp.send_message.return_value = {}
        smtp_context = Mock()
        smtp_context.__enter__ = Mock(return_value=smtp)
        smtp_context.__exit__ = Mock(return_value=False)
        with patch.dict("os.environ", {
            "SMTP_HOST": "",
            "SMTP_PORT": "",
            "SMTP_FROM": "",
            "SMTP_USER": "sender@qq.com",
            "SMTP_PASSWORD": "authorization-code",
            "ALERT_RECIPIENTS": "first@qq.com,second@qq.com",
        }, clear=True), patch.object(
            monitor.smtplib, "SMTP_SSL", return_value=smtp_context
        ) as smtp_ssl:
            monitor.smtp_sender()("subject", "body")

        self.assertEqual(smtp_ssl.call_args.args[:2], ("smtp.qq.com", 465))

    def test_rejected_smtp_recipient_fails_delivery(self):
        smtp = Mock()
        smtp.send_message.return_value = {
            "first@qq.com": (550, b"recipient rejected")
        }
        smtp_context = Mock()
        smtp_context.__enter__ = Mock(return_value=smtp)
        smtp_context.__exit__ = Mock(return_value=False)
        with patch.dict("os.environ", {
            "SMTP_USER": "sender@qq.com",
            "SMTP_PASSWORD": "authorization-code",
            "ALERT_RECIPIENTS": "first@qq.com,second@qq.com",
        }, clear=True), patch.object(
            monitor.smtplib, "SMTP_SSL", return_value=smtp_context
        ):
            with self.assertRaisesRegex(OSError, "rejected"):
                monitor.smtp_sender()("subject", "body")

    def test_state_changes_only_after_successful_email(self):
        match = monitor.find_matches([trade("a", "11000")])[0]
        report = {
            "wallet": monitor.WALLET,
            "window_start": "a",
            "window_end": "b",
            "trade_rows": 1,
            "matches": [match],
        }
        state = {}
        send = Mock(side_effect=OSError("offline"))

        with self.assertRaises(OSError):
            monitor.send_new_alerts(report, state, send)
        self.assertEqual(state, {})

        send.side_effect = None
        self.assertTrue(monitor.send_new_alerts(report, state, send))
        self.assertFalse(monitor.send_new_alerts(report, state, send))
        self.assertEqual(send.call_count, 2)

    def test_first_email_run_records_baseline_without_sending(self):
        report = {
            "wallet": monitor.WALLET,
            "window_start": "a",
            "window_end": "b",
            "trade_rows": 1,
            "matches": monitor.find_matches([trade("a", "11000")]),
        }
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "alerts.json"
            sender = Mock()
            with patch.object(monitor, "scan", return_value=report), patch.object(
                monitor, "smtp_sender", return_value=sender
            ):
                result = monitor.run_once(monitor.WALLET, 24, state_path, email=True)

            self.assertEqual(result, 0)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertIn("_initialized", state)
            self.assertIn("0xabc:1", state)
            sender.assert_not_called()

    def test_initialized_run_sends_new_match(self):
        report = {
            "wallet": monitor.WALLET,
            "window_start": "a",
            "window_end": "b",
            "trade_rows": 1,
            "matches": monitor.find_matches([trade("a", "11000")]),
        }
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "alerts.json"
            state_path.write_text(
                json.dumps({"_initialized": {"at": "earlier"}}), encoding="utf-8"
            )
            sender = Mock()
            with patch.object(monitor, "scan", return_value=report), patch.object(
                monitor, "smtp_sender", return_value=sender
            ):
                monitor.run_once(monitor.WALLET, 24, state_path, email=True)

            sender.assert_called_once()
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertIn("0xabc:1", state)

    def test_first_email_run_can_send_current_report(self):
        report = {
            "wallet": monitor.WALLET,
            "window_start": "a",
            "window_end": "b",
            "trade_rows": 1,
            "matches": monitor.find_matches([trade("a", "11000")]),
        }
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "alerts.json"
            sender = Mock()
            with patch.object(monitor, "scan", return_value=report), patch.object(
                monitor, "smtp_sender", return_value=sender
            ):
                monitor.run_once(
                    monitor.WALLET,
                    24,
                    state_path,
                    email=True,
                    send_current_on_first_run=True,
                )

            sender.assert_called_once()
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertIn("_initialized", state)
            self.assertIn("0xabc:1", state)

    def test_forced_current_report_sends_without_changing_state(self):
        report = {
            "wallet": monitor.WALLET,
            "window_start": "a",
            "window_end": "b",
            "trade_rows": 1,
            "matches": monitor.find_matches([trade("a", "11000")]),
        }
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "alerts.json"
            original = {"_initialized": {"at": "earlier"}, "existing": {}}
            state_path.write_text(json.dumps(original), encoding="utf-8")
            sender = Mock()
            with patch.object(monitor, "scan", return_value=report), patch.object(
                monitor, "smtp_sender", return_value=sender
            ):
                monitor.run_once(
                    monitor.WALLET,
                    24,
                    state_path,
                    email=True,
                    force_current_report=True,
                )

            sender.assert_called_once()
            self.assertEqual(
                json.loads(state_path.read_text(encoding="utf-8")), original
            )


if __name__ == "__main__":
    unittest.main()
