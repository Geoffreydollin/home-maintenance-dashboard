"""Tests for storage's pure state transforms (no file I/O)."""
import unittest

import storage


def _state():
    return {
        "tasks": [
            {"id": "a", "name": "Change AC filter", "next_due": "2026-01-01"},
            {"id": "b", "name": "Flush water heater", "next_due": "2026-03-01"},
        ],
        "history": [
            {"task_id": "a", "completed_at": "2025-10-01T09:00:00"},
            {"task_id": "b", "completed_at": "2025-11-01T09:00:00"},
            {"task_id": "a", "completed_at": "2025-12-23T08:00:00"},  # most recent for a
        ],
    }


class RevertLastCompletion(unittest.TestCase):
    def test_removes_only_the_latest_entry_for_that_task(self):
        state = _state()
        task = storage.revert_last_completion(state, "a", "2026-01-01")
        self.assertIsNotNone(task)
        a_entries = [h for h in state["history"] if h["task_id"] == "a"]
        # The newer "a" completion is gone; the older one remains.
        self.assertEqual([h["completed_at"] for h in a_entries], ["2025-10-01T09:00:00"])

    def test_restores_prev_due_and_leaves_other_tasks_alone(self):
        state = _state()
        storage.revert_last_completion(state, "a", "2026-01-01")
        self.assertEqual(state["tasks"][0]["next_due"], "2026-01-01")
        # Task b's history and due date are untouched.
        b_entries = [h for h in state["history"] if h["task_id"] == "b"]
        self.assertEqual(len(b_entries), 1)
        self.assertEqual(state["tasks"][1]["next_due"], "2026-03-01")

    def test_prev_due_may_be_none_for_as_needed(self):
        state = _state()
        task = storage.revert_last_completion(state, "b", None)
        self.assertIsNone(task["next_due"])

    def test_unknown_task_returns_none_and_changes_nothing(self):
        state = _state()
        before = len(state["history"])
        self.assertIsNone(storage.revert_last_completion(state, "zzz", "2026-01-01"))
        self.assertEqual(len(state["history"]), before)

    def test_no_history_for_task_still_sets_due(self):
        state = {"tasks": [{"id": "c", "next_due": "2026-05-01"}], "history": []}
        task = storage.revert_last_completion(state, "c", "2026-04-01")
        self.assertEqual(task["next_due"], "2026-04-01")
        self.assertEqual(state["history"], [])


if __name__ == "__main__":
    unittest.main()
