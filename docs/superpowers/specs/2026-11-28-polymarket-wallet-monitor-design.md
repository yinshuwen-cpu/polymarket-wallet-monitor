# Polymarket Wallet Monitor Design

## Goal

Monitor wallet `0xfea31bc088000ff909be1dfd8d0e3f2c7ef2d227` every 20 minutes with the public Polymarket Data API. Alert the two secret-configured recipients when filled BUY activity for the same market and outcome totals strictly more than USD 10,000 during the rolling previous 24 hours.

## Architecture

A dependency-free Python command performs one scan and exits. GitHub Actions invokes it on a 20-minute UTC cron schedule and through manual dispatch. The scanner retrieves all paginated wallet TRADE activity in the exact 24-hour window, deduplicates fills, groups buys by condition ID and token ID, and sends one SMTP email containing every newly eligible group.

GitHub Actions runners are ephemeral, so successful alerts are recorded in `state/alerts.json`. The workflow commits that file after the SMTP server confirms delivery. Workflow concurrency prevents overlapping scans. An email or API failure returns a nonzero exit code and leaves alert state unchanged so the next run can retry.

## Configuration and security

The monitored wallet is committed configuration. The sending mailbox, its SMTP authorization code, and the comma-separated recipients are supplied through GitHub Actions secrets named `SMTP_USER`, `SMTP_PASSWORD`, and `ALERT_RECIPIENTS`. Optional repository secrets can override `SMTP_HOST`, `SMTP_PORT`, and `SMTP_FROM`. No email address or login secret is stored in source control or logs.

## Alert semantics

Aggregation is per Polymarket condition and outcome token. Only `TRADE` rows whose side is `BUY` count. A total equal to USD 10,000 does not alert. A total above USD 10,000 alerts once for that stable market/outcome key. Duplicate API rows do not increase the total. The email includes market title, outcome, amount, fill count, latest trade time in Asia/Shanghai, and an event link when available.

## Verification

Unit tests cover pagination, the exact 24-hour boundary, strict threshold behavior, grouping, duplicate rows, multiple recipients, state changes only after successful email, and API failure behavior. A dry-run mode exercises API collection without SMTP or state mutation.
