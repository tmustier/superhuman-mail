"""Tests for _local thread reads and search against a minimal Superhuman cache DB."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

from superhuman_mail import _local
from superhuman_mail.cli import main

FORWARD_SNIPPET = (
    "Sent from my iPhone Begin forwarded message: From: Venue <events@venue.example> "
    "Date: 2 December 2026 To: someone@example.com Subject: Clearance sale"
)
FORWARD_FULL = (
    "Sent from my iPhone\n\nBegin forwarded message:\n\nFrom: Venue <events@venue.example>\n"
    "Date: 2 December 2026\nTo: someone@example.com\nSubject: Clearance sale\n\n"
    "WAREHOUSE CLEARANCE SALE\n\nShop menswear, footwear and tailoring with up to 80% off.\n"
    "Doors open at 10am on Saturday at the usual address.\uf8f5 "
)


def _make_db(path: Path, *, fts3_content: str | None, fts5_content: str | None) -> Path:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE threads (thread_id TEXT PRIMARY KEY NOT NULL, json TEXT, sort INTEGER, in_spam_trash BOOLEAN);
        CREATE TABLE list_ids (list_id TEXT NOT NULL, thread_id TEXT NOT NULL, sort INTEGER);
        CREATE VIRTUAL TABLE thread_search USING fts3 (thread_id, subject, content);
        CREATE TABLE thread_search_fts5_content (id INTEGER PRIMARY KEY, c0, c1, c2);
        """
    )
    message = {
        "id": "m1",
        "from": {"email": "friend@example.com", "name": "Friend"},
        "to": [{"email": "me@example.com"}],
        "subject": "Fwd: Clearance sale",
        "date": "2026-12-02T20:05:00.000Z",
        "snippet": FORWARD_SNIPPET,
        "labelIds": ["INBOX"],
    }
    conn.execute(
        "INSERT INTO threads VALUES (?, ?, ?, 0)",
        ("t1", json.dumps({"id": "t1", "messages": [message]}), 1764705900000),
    )
    if fts3_content is not None:
        conn.execute(
            "INSERT INTO thread_search (thread_id, subject, content) VALUES (?, ?, ?)",
            ("t1", "Fwd: Clearance sale", fts3_content),
        )
    if fts5_content is not None:
        conn.execute(
            "INSERT INTO thread_search_fts5_content (c0, c1, c2) VALUES (?, ?, ?)",
            ("t1", "Fwd: Clearance sale", fts5_content),
        )
    conn.commit()
    conn.close()
    return path


class TestThreadMessagesBody:
    def test_reads_full_body_from_fts5_when_thread_missing_from_fts3(self, tmp_path):
        db = _make_db(tmp_path / "cache.sqlite3", fts3_content=None, fts5_content=FORWARD_FULL)
        with patch.object(_local, "get_db_path", return_value=db):
            messages = _local.get_messages("t1", account="me@example.com")
        body = messages[0]["body"]["text"]
        assert "Doors open at 10am on Saturday" in body
        assert len(body) > len(FORWARD_SNIPPET)

    def test_prefers_fts3_content_when_present(self, tmp_path):
        db = _make_db(
            tmp_path / "cache.sqlite3",
            fts3_content=FORWARD_FULL,
            fts5_content=FORWARD_SNIPPET + " fts5 variant",
        )
        with patch.object(_local, "get_db_path", return_value=db):
            messages = _local.get_messages("t1", account="me@example.com")
        assert "Doors open at 10am on Saturday" in messages[0]["body"]["text"]

    def test_falls_back_to_snippet_without_any_search_content(self, tmp_path):
        db = _make_db(tmp_path / "cache.sqlite3", fts3_content=None, fts5_content=None)
        with patch.object(_local, "get_db_path", return_value=db):
            messages = _local.get_messages("t1", account="me@example.com")
        assert messages[0]["body"]["text"] == FORWARD_SNIPPET


class TestThreadSearchSnippets:
    def test_search_includes_snippets_by_default(self, tmp_path):
        db = _make_db(tmp_path / "cache.sqlite3", fts3_content=FORWARD_FULL, fts5_content=None)
        with patch.object(_local, "get_db_path", return_value=db):
            threads = _local.search_threads("clearance", account="me@example.com")
        assert threads[0]["snippet"] == FORWARD_SNIPPET

    def test_cli_no_snippets_omits_snippet_text(self, tmp_path, capsys):
        db = _make_db(tmp_path / "cache.sqlite3", fts3_content=FORWARD_FULL, fts5_content=None)
        with patch.object(_local, "get_db_path", return_value=db):
            code = main(["thread", "search", "clearance", "--no-snippets"])
        out = capsys.readouterr().out
        assert code == 0
        thread = json.loads(out)["data"]["threads"][0]
        assert thread["thread_id"] == "t1"
        assert thread["subject"] == "Fwd: Clearance sale"
        assert "snippet" not in thread
        assert "Begin forwarded message" not in out
