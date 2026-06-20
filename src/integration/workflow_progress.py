#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Config-driven workflow progress builder for the data-preparation lifecycle."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Iterable, List


class WorkflowProgressBuilder:
    """Convert backend lifecycle stages into one contiguous platform progress bar."""

    def __init__(self, config: Any):
        self.config = config

    def build(
        self,
        *,
        stages: List[Dict[str, Any]],
        next_actions: List[Dict[str, Any]],
        ready_for_training_handoff: bool,
    ) -> Dict[str, Any]:
        stage_order = self._stage_order(stages)
        labels = self._mapping("workflow.progress.stage_labels")
        complete_statuses = self._status_set("workflow.progress.complete_statuses")
        blocking_statuses = self._status_set("workflow.progress.blocking_statuses")
        stage_by_key = {
            str(stage.get("key")): stage
            for stage in stages
            if stage.get("key") is not None
        }

        progress_stages: List[Dict[str, Any]] = []
        completed_stage_count = 0
        current_stage_key = None
        locked_by_prior_stage = False

        for key in stage_order:
            source = deepcopy(
                stage_by_key.get(key, {"key": key, "status": "empty", "metrics": {}})
            )
            status = self._normalize_status(source.get("status"))
            intrinsic_complete = status in complete_statuses
            complete = intrinsic_complete and not locked_by_prior_stage
            current = False
            blocked = False

            if complete:
                completed_stage_count += 1
            elif current_stage_key is None:
                current_stage_key = key
                current = True
                blocked = status in blocking_statuses
                locked_by_prior_stage = True

            progress_stages.append(
                {
                    "key": key,
                    "label": str(labels.get(key) or key),
                    "status": status,
                    "metrics": dict(source.get("metrics") or {}),
                    "intrinsic_complete": intrinsic_complete,
                    "complete": complete,
                    "current": current,
                    "blocked": blocked,
                    "locked_by_prior_stage": locked_by_prior_stage
                    and current_stage_key != key,
                }
            )

        if progress_stages and current_stage_key is None:
            progress_stages[-1]["current"] = True
            current_stage_key = progress_stages[-1]["key"]

        total_stage_count = len(progress_stages)
        completion_percent = (
            int(round((completed_stage_count / total_stage_count) * 100))
            if total_stage_count
            else 0
        )

        return {
            "stage_order": stage_order,
            "stages": progress_stages,
            "completed_stage_count": completed_stage_count,
            "total_stage_count": total_stage_count,
            "completion_percent": completion_percent,
            "current_stage_key": current_stage_key,
            "current_stage_label": self._stage_label(progress_stages, current_stage_key),
            "next_action": deepcopy(next_actions[0]) if next_actions else None,
            "ready_for_training_handoff": bool(ready_for_training_handoff),
        }

    def _stage_order(self, stages: List[Dict[str, Any]]) -> List[str]:
        configured = self._list("workflow.progress.stage_order")
        if configured:
            return configured
        return [
            str(stage.get("key"))
            for stage in stages
            if stage.get("key") is not None
        ]

    def _stage_label(
        self,
        stages: List[Dict[str, Any]],
        stage_key: str | None,
    ) -> str | None:
        for stage in stages:
            if stage.get("key") == stage_key:
                return str(stage.get("label") or stage_key)
        return stage_key

    def _status_set(self, key: str) -> set[str]:
        return set(self._list(key))

    def _list(self, key: str) -> List[str]:
        value = self.config.get(key)
        if value is None:
            return []
        if isinstance(value, str):
            items = value.split(",")
        elif isinstance(value, Iterable):
            items = value
        else:
            items = [value]
        return [
            str(item).strip().lower()
            for item in items
            if str(item).strip()
        ]

    def _mapping(self, key: str) -> Dict[str, Any]:
        value = self.config.get(key, {})
        return dict(value) if isinstance(value, dict) else {}

    def _normalize_status(self, status: Any) -> str:
        return str(status or "empty").strip().lower()
