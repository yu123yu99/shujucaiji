#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Workflow next-action metadata shared by lifecycle and preparation services."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict


class WorkflowActionResolver:
    """Resolve user-facing workflow actions from configuration.

    Services decide *which* action is needed from current data state; this helper
    enriches that action with configurable UI routing metadata.
    """

    OPTIONAL_FIELDS = ("target_tab", "target_section", "cta_label")

    def __init__(self, config: Any):
        self.config = config

    def build(
        self,
        key: str,
        fallback_label: str,
        fallback_description: str,
    ) -> Dict[str, str]:
        configured = self._configured_action(key)
        action = {
            "key": key,
            "label": str(configured.get("label") or fallback_label),
            "description": str(
                configured.get("description") or fallback_description
            ),
        }
        for field in self.OPTIONAL_FIELDS:
            value = configured.get(field)
            if value is not None and str(value).strip():
                action[field] = str(value).strip()
        return action

    def _configured_action(self, key: str) -> Dict[str, Any]:
        action = self._config_get(f"workflow.next_actions.{key}", None)
        if isinstance(action, dict):
            return deepcopy(action)

        actions = self._config_get("workflow.next_actions", {})
        if isinstance(actions, dict) and isinstance(actions.get(key), dict):
            return deepcopy(actions[key])
        return {}

    def _config_get(self, key: str, default: Any) -> Any:
        getter = getattr(self.config, "get", None)
        if not callable(getter):
            return default
        return getter(key, default)
