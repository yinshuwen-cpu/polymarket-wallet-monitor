"""One-shot Polymarket wallet monitor for GitHub Actions."""

import argparse
import json
import os
import re
import smtplib
import ssl
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


WALLET = "0xfea31bc088000ff909be1dfd8d0e3f2c7ef2d227"
DATA_API = "https://data-api.polymarket.com"
THRESHOLD = Decimal("10000")
SHANGHAI = timezone(timedelta(hours=8))


def read_json(url, params=None):
    if params:
        url += "?" + urlencode(params)
    request = Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "PolymarketWalletMonitor/3"},
    )
    for attempt in range(3):
        try:
            with urlopen(request, timeout=20) as response:
                return json.load(response, parse_float=Decimal)
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            retry_after = exc.headers.get("Retry-After", "")
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
            retry_after = ""
        time.sleep(min(60, int(retry_after)) if retry_after.isdigit() else 2 ** attempt)


def fetch_trades(read, wallet, start, end):
    params = {
        "user": wallet,
        "start": start,
        "end": end,
        "type": "TRADE",
        "limit": 100,
    }
    seen_cursors = set()
    rows = []
    while True:
        page = read(DATA_API + "/v2/activity", params.copy())
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise ValueError("Unexpected Polymarket activity response")
        for row in page["data"]:
            row_wallet = str(row.get("proxy_wallet") or row.get("proxyWallet") or "").lower()
            if row_wallet != wallet:
                raise ValueError("Activity wallet does not match the requested address")
            timestamp = int(row["timestamp"])
            if start <= timestamp < end:
                rows.append(row)

        pagination = page.get("pagination")
        if not isinstance(pagination, dict) or "next_cursor" not in pagination:
            raise ValueError("Polymarket response is missing cursor pagination")
        cursor = pagination["next_cursor"]
        if not cursor:
            if pagination.get("has_more"):
                raise ValueError("Polymarket reports more rows but supplied no cursor")
            return rows
        if not isinstance(cursor, str) or cursor in seen_cursors:
            raise ValueError("Polymarket returned an invalid or repeated cursor")
        seen_cursors.add(cursor)
        params["cursor"] = cursor


def field(row, snake, camel=None, fallback=None):
    value = row.get(snake)
    if value is None and camel:
        value = row.get(camel)
    if value is None and fallback:
        value = row.get(fallback)
    return value


def find_matches(rows):
    groups = {}
    seen = set()
    for row in rows:
        if row.get("type") != "TRADE" or row.get("side") != "BUY":
            continue

        condition = str(field(row, "condition_id", "conditionId") or "")
        token = str(field(row, "token_id", "tokenId", "asset") or "")
        transaction = field(row, "transaction_hash", "transactionHash")
        if not condition or not token or not transaction:
            raise ValueError("Buy activity is missing condition, token, or transaction ID")

        amount = field(row, "usdc_size", "usdcSize")
        if amount is None:
            amount = Decimal(str(row["size"])) * Decimal(str(row["price"]))
        amount = Decimal(str(amount))
        if not amount.is_finite() or amount < 0:
            raise ValueError("Buy activity contains an invalid amount")

        timestamp = int(row["timestamp"])
        identity = (
            transaction,
            condition,
            token,
            timestamp,
            str(row.get("size")),
            str(row.get("price")),
            amount,
        )
        if identity in seen:
            continue
        seen.add(identity)

        key = condition + ":" + token
        group = groups.setdefault(
            key,
            {
                "key": key,
                "amount": Decimal(0),
                "fills": 0,
                "latest": timestamp,
                "title": row.get("title") or condition,
                "outcome": row.get("outcome") or token,
                "event_slug": field(row, "event_slug", "eventSlug") or "",
            },
        )
        event_slug = field(row, "event_slug", "eventSlug")
        if event_slug:
            if group["event_slug"] and group["event_slug"] != event_slug:
                raise ValueError("One market/outcome group has conflicting event slugs")
            group["event_slug"] = event_slug
        group["amount"] += amount
        group["fills"] += 1
        group["latest"] = max(group["latest"], timestamp)

    return sorted(
        (group for group in groups.values() if group["amount"] > THRESHOLD),
        key=lambda group: group["amount"],
        reverse=True,
    )


def local_time(epoch):
    return datetime.fromtimestamp(epoch, SHANGHAI).isoformat(timespec="seconds")


def scan(wallet, hours):
    end = int(time.time())
    start = end - hours * 3600
    rows = fetch_trades(read_json, wallet, start, end)
    return {
        "wallet": wallet,
        "window_start": local_time(start),
        "window_end": local_time(end),
        "trade_rows": len(rows),
        "matches": find_matches(rows),
    }


def format_report(report):
    lines = [
        "Polymarket 钱包监控告警",
        "钱包：" + report["wallet"],
        "统计窗口：" + report["window_start"] + " 至 " + report["window_end"],
        "规则：同一市场、同一买入方向，24 小时累计买入严格超过 10,000 美元。",
        "命中数量：" + str(len(report["matches"])),
        "",
    ]
    for group in report["matches"]:
        lines.extend(
            [
                "市场：" + group["title"],
                "方向：" + group["outcome"],
                "累计买入：USD {:,.2f}".format(group["amount"]),
                "成交笔数：" + str(group["fills"]),
                "最后成交时间：" + local_time(group["latest"]),
            ]
        )
        if group["event_slug"]:
            lines.append(
                "链接：https://polymarket.com/event/"
                + quote(group["event_slug"], safe="")
            )
        lines.append("")
    return "\n".join(lines)


def smtp_sender():
    host = os.environ.get("SMTP_HOST") or "smtp.qq.com"
    port = int(os.environ.get("SMTP_PORT") or "465")
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    sender = os.environ.get("SMTP_FROM") or user
    recipients = tuple(
        address.strip()
        for address in os.environ.get("ALERT_RECIPIENTS", "").split(",")
        if address.strip()
    )
    if not user or not password or not sender or not recipients:
        raise ValueError(
            "SMTP_USER, SMTP_PASSWORD, and ALERT_RECIPIENTS must be configured"
        )
    if any("@" not in address for address in recipients):
        raise ValueError("ALERT_RECIPIENTS contains an invalid email address")

    def send(subject, body):
        message = EmailMessage()
        message["From"] = sender
        message["To"] = ", ".join(recipients)
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP_SSL(
            host, port, timeout=20, context=ssl.create_default_context()
        ) as mail:
            mail.login(user, password)
            rejected = mail.send_message(message)
            if rejected:
                raise OSError(
                    "SMTP rejected recipients: {}".format(
                        ", ".join(sorted(rejected))
                    )
                )

    return send


def send_new_alerts(report, state, send):
    new_matches = [group for group in report["matches"] if group["key"] not in state]
    if not new_matches:
        return False

    new_report = dict(report, matches=new_matches)
    subject = "Polymarket 钱包告警：{} 个新命中".format(len(new_matches))
    send(subject, format_report(new_report))
    for group in new_matches:
        state[group["key"]] = {
            "alerted_at": report["window_end"],
            "latest_trade": group["latest"],
        }
    return True


def load_state(path):
    if not path.exists():
        return {}
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise ValueError("Alert state must be a JSON object")
    return state


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def run_once(
    wallet,
    hours,
    state_path,
    email=False,
    dry_run=False,
    send_current_on_first_run=False,
    force_current_report=False,
):
    report = scan(wallet, hours)
    print(format_report(report))
    if dry_run or not email:
        return 0

    if force_current_report:
        if report["matches"]:
            smtp_sender()(
                "Polymarket 24小时监控测试：{} 个命中".format(len(report["matches"])),
                format_report(report),
            )
            print("Forced current report sent; alert state unchanged.")
        return 0

    state = load_state(state_path)
    if "_initialized" not in state:
        state["_initialized"] = {"at": report["window_end"]}
        for group in report["matches"]:
            state[group["key"]] = {
                "alerted_at": report["window_end"],
                "latest_trade": group["latest"],
            }
        if send_current_on_first_run and report["matches"]:
            smtp_sender()(
                "Polymarket 首次监控测试：{} 个命中".format(len(report["matches"])),
                format_report(report),
            )
        save_state(state_path, state)
        if send_current_on_first_run and report["matches"]:
            print("Initial report sent and baseline recorded.")
        else:
            print(
                "Initial baseline recorded for {} existing matches; no email sent.".format(
                    len(report["matches"])
                )
            )
        return 0

    if send_new_alerts(report, state, smtp_sender()):
        save_state(state_path, state)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wallet", default=WALLET, type=str.lower)
    parser.add_argument("--hours", default=24, type=int)
    parser.add_argument("--state", type=Path, default=Path("state/alerts.json"))
    parser.add_argument("--email", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--send-current-on-first-run", action="store_true")
    parser.add_argument("--force-current-report", action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"0x[0-9a-f]{40}", args.wallet) or args.hours < 1:
        parser.error("Invalid wallet or lookback window")
    try:
        return run_once(
            args.wallet,
            args.hours,
            args.state,
            args.email,
            args.dry_run,
            args.send_current_on_first_run,
            args.force_current_report,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print("Polymarket monitor failed: {}".format(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
