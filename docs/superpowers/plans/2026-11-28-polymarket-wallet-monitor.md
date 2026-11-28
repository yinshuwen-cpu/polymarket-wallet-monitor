# Polymarket Wallet Monitor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a ready-to-upload GitHub Actions repository that checks the configured Polymarket wallet every 20 minutes and emails two recipients for new rolling-24-hour BUY totals above USD 10,000.

**Architecture:** A dependency-free Python one-shot scanner calls the official public Data API, aggregates qualifying activity, sends SMTP alerts, and persists deduplication state only after delivery. A serialized GitHub Actions workflow schedules scans and commits changed state.

**Tech Stack:** Python 3.12 standard library, `unittest`, GitHub Actions, QQ Mail-compatible SMTP over TLS.

## Global Constraints

- Monitor wallet `0xfea31bc088000ff909be1dfd8d0e3f2c7ef2d227`.
- Use a rolling 24-hour window and run every 20 minutes.
- Alert totals strictly greater than USD 10,000 for the same market and outcome.
- Send alerts to the two addresses configured in `ALERT_RECIPIENTS`.
- Store credentials and recipient addresses only in GitHub Actions secrets.
- Update deduplication state only after SMTP delivery succeeds.

---

### Task 1: Scanner behavior

**Files:**
- Create: `wallet_monitor.py`
- Test: `tests/test_wallet_monitor.py`

**Interfaces:**
- Consumes: Polymarket Data API `/v2/activity` JSON pages and SMTP environment variables.
- Produces: `fetch_trades`, `find_matches`, `send_new_alerts`, and a one-shot CLI.

- [x] Write tests for pagination, window boundaries, strict threshold, grouping, deduplication, recipients, and delivery-state ordering.
- [x] Run `py -m unittest discover -s tests -v` and confirm failure because `wallet_monitor` does not exist.
- [x] Implement the minimal scanner and mailer.
- [x] Run `py -m unittest discover -s tests -v` and confirm all tests pass.

### Task 2: Scheduled workflow and operator guide

**Files:**
- Create: `.github/workflows/monitor.yml`
- Create: `state/alerts.json`
- Create: `.gitignore`
- Create: `README.md`

**Interfaces:**
- Consumes: GitHub secrets `SMTP_USER` and `SMTP_PASSWORD` plus the scanner CLI.
- Produces: a serialized 20-minute schedule, manual dry run, persisted state, and exact deployment instructions.

- [x] Add a UTC schedule at minutes 7, 27, and 47, manual dispatch, Python setup, scanner execution, and state-only commit.
- [x] Document repository creation, QQ SMTP authorization, secrets, manual testing, expected output, and troubleshooting.
- [x] Compile Python, run the complete test suite, parse the workflow YAML, and inspect the archive contents.
