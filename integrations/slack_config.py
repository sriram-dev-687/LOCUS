"""Local Slack setup for opt-in desk notifications and signed reviews."""

import os
import re
import sys
from getpass import getpass
from pathlib import Path
from tempfile import NamedTemporaryFile

from dotenv import dotenv_values

from connectors.remote import endpoint

FILE = Path(__file__).resolve().parents[1] / ".env.slack"
REVIEW = "LOCUS_REVIEW_URL"
WEBHOOK = "LOCUS_SLACK_WEBHOOK"
AUTO = "LOCUS_SLACK_AUTO_NOTIFY"
CALLBACK = (
    "LOCUS_SLACK_TEAM",
    "LOCUS_SLACK_CHANNEL",
    "LOCUS_SLACK_REVIEWERS",
    "LOCUS_SLACK_SIGNING_SECRET",
)
FIELDS = (REVIEW, WEBHOOK, AUTO, *CALLBACK)


def workspace(webhook):
    match = re.fullmatch(
        r"https://hooks\.slack(?:-gov)?\.com/services/(T[A-Z0-9]+)/[A-Z0-9]+/[a-zA-Z0-9_-]+",
        webhook,
    )
    if not match:
        raise ValueError("Use an incoming webhook URL from the Slack app settings.")
    return match[1]


def check(values):
    if values.get(AUTO) == "1":
        workspace(values.get(WEBHOOK) or "")
        return
    missing = [key for key in (REVIEW, WEBHOOK, *CALLBACK) if not values.get(key)]
    if missing:
        raise ValueError("Missing " + ", ".join(missing) + ". Run slack --setup.")
    endpoint(values[REVIEW])
    team, channel, reviewers, secret = (values[key] for key in CALLBACK)
    if team != workspace(values[WEBHOOK]):
        raise ValueError("Slack workspace and webhook do not match.")
    if not re.fullmatch(r"[CG][A-Z0-9]+", channel):
        raise ValueError("Enter the Slack channel ID, not the channel name.")
    if not all(re.fullmatch(r"[UW][A-Z0-9]+", user) for user in reviewers.split(",")):
        raise ValueError("Use comma-separated Slack member IDs.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,}", secret):
        raise ValueError("Enter the app signing secret from Basic Information.")


def read_file():
    if FILE.is_symlink() or (FILE.exists() and not FILE.is_file()):
        raise ValueError("Expected a regular local .env.slack file.")
    if not FILE.exists():
        return {}
    return dotenv_values(FILE, interpolate=False, encoding="utf-8-sig")


def load(keys):
    values = read_file()
    for key in keys:
        if values.get(key):
            os.environ.setdefault(key, values[key])


def setup(*, notifications=False):
    if not sys.stdin.isatty():
        raise ValueError("Run slack --setup in an interactive terminal.")
    previous = read_file()
    if set(previous) - set(FIELDS):
        raise ValueError("Unrelated entries in .env.slack. Use a Slack-only file.")
    if any(previous.get(key) for key in (WEBHOOK, *CALLBACK)) and (
        input("Replace existing .env.slack settings? [y/N] ").strip().lower() != "y"
    ):
        return
    if notifications:
        print(
            "Enable plain Slack notices for new desk reports (incident ID and severity)."
        )
    else:
        print("Use the incoming webhook and signing secret from the same Slack app.")
    webhook = getpass("New incoming webhook (hidden): ").strip()
    team = workspace(webhook)
    values = {WEBHOOK: webhook, AUTO: "1" if notifications else "0"}
    if not notifications:
        channel = input("Channel ID, not #channel-name: ").strip()
        reviewers = input("Reviewer member ID(s), separated by commas: ")
        secret = getpass("App signing secret (hidden): ").strip()
        values.update(
            {
                REVIEW: previous.get(REVIEW) or "http://127.0.0.1:8080",
                CALLBACK[0]: team,
                CALLBACK[1]: channel,
                CALLBACK[2]: ",".join(user.strip() for user in reviewers.split(",")),
                CALLBACK[3]: secret,
            }
        )
    check(values)
    with NamedTemporaryFile(
        mode="w", encoding="utf8", dir=FILE.parent, prefix=".env.slack-", delete=False
    ) as tmp:
        tmp.writelines(f"{key}={value}\n" for key, value in values.items())
    Path(tmp.name).replace(FILE)
    print("Saved .env.slack locally. No Slack message sent. Run slack --check next.")
