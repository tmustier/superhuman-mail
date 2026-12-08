"""Tests for draft.detach — removing an attachment from an existing draft."""
from __future__ import annotations

import json
from unittest.mock import patch

from superhuman_mail import draft as _draft
from superhuman_mail.cli import main


def _userdata(*attachments: dict) -> dict:
    return {
        "historyId": 41,
        "messages": {
            "draft00abc": {
                "draft": {"id": "draft00abc", "threadId": "t1", "body": "<div>See attached</div>"},
                "attachments": {a["uuid"]: a for a in attachments},
            }
        },
    }


OLD = {"uuid": "uuid-old", "name": "pricing.xlsx", "discardedAt": None}
OTHER = {"uuid": "uuid-other", "name": "deck.pdf", "discardedAt": None}
GONE = {"uuid": "uuid-gone", "name": "pricing.xlsx", "discardedAt": "2026-12-01T00:00:00Z"}


def _run(userdata: dict, attachment: str):
    writes: list = []

    def _fake_write(w, history_id=None):
        writes.append((w, history_id))
        return {"currentHistoryId": 42}

    with (
        patch.object(_draft._thread, "userdata_raw", return_value=userdata),
        patch.object(_draft._thread, "current_history_id", return_value=41),
        patch.object(_draft, "_write_userdata_message", side_effect=_fake_write),
        patch.object(_draft._config, "api", return_value="gid"),
    ):
        result = _draft.detach("t1", "draft00abc", attachment)
    return result, writes


class TestDraftDetach:
    def test_detach_by_filename_soft_deletes_only_that_attachment(self):
        result, writes = _run(_userdata(OLD, OTHER, GONE), "pricing.xlsx")
        assert result["status"] == "succeeded"
        assert result["data"]["attachment_uuid"] == "uuid-old"
        assert result["data"]["remaining_attachments"] == [{"attachment_uuid": "uuid-other", "filename": "deck.pdf"}]
        assert len(writes) == 1
        (write,), history_id = writes[0]
        assert write["path"] == "users/gid/threads/t1/messages/draft00abc/attachments/uuid-old/discardedAt"
        assert write["value"]
        assert history_id == 41

    def test_detach_by_uuid(self):
        result, writes = _run(_userdata(OLD, OTHER), "uuid-other")
        assert result["status"] == "succeeded"
        assert writes[0][0][0]["path"].endswith("/attachments/uuid-other/discardedAt")

    def test_unknown_attachment_fails_without_writing(self):
        result, writes = _run(_userdata(OLD, GONE), "missing.csv")
        assert result["status"] == "failed"
        assert result["errors"][0]["code"] == "ATTACHMENT_NOT_FOUND"
        assert "uuid-old (pricing.xlsx)" in result["errors"][0]["hint"]
        assert writes == []

    def test_duplicate_filename_requires_uuid(self):
        dup = {"uuid": "uuid-dup", "name": "pricing.xlsx", "discardedAt": None}
        result, writes = _run(_userdata(OLD, dup), "pricing.xlsx")
        assert result["errors"][0]["code"] == "AMBIGUOUS_ATTACHMENT"
        assert writes == []

    def test_missing_draft_fails_without_writing(self):
        result, writes = _run({"messages": {}}, "pricing.xlsx")
        assert result["errors"][0]["code"] == "DRAFT_NOT_FOUND"
        assert writes == []

    def test_cli_dispatches_draft_detach(self, capsys):
        with patch("superhuman_mail.cli._draft.detach", return_value={"status": "succeeded", "command": "draft.detach", "data": {}, "errors": [], "warnings": []}) as detach:
            code = main(["draft", "detach", "t1", "draft00abc", "pricing.xlsx"])
        assert code == 0
        detach.assert_called_once_with("t1", "draft00abc", "pricing.xlsx")
        assert json.loads(capsys.readouterr().out)["status"] == "succeeded"
