from __future__ import annotations

from collections import Counter
from copy import deepcopy
from typing import Any, Dict, Iterable


class AnnotationQualityService:
    """Evaluate latest generic-asset annotations against one config policy."""

    def __init__(self, config: Any):
        self.config = config
        self.enabled = self._required_bool("annotation_quality.generic.enabled")
        self.blocking_severities = {
            str(item).strip().lower()
            for item in self._required_list(
                "annotation_quality.generic.blocking_severities"
            )
            if str(item).strip()
        }
        if not self.blocking_severities:
            raise ValueError(
                "Configuration 'annotation_quality.generic.blocking_severities' "
                "must not be empty."
            )
        self.issue_limit = self._positive_int(
            "annotation_quality.generic.issue_limit"
        )
        self.require_non_empty_custom_payload = self._required_bool(
            "annotation_quality.generic.require_non_empty_custom_payload"
        )
        self.minimum_confidence_by_source = self._confidence_thresholds()
        self.templates = self._templates_by_type()

    def evaluate_asset(
        self,
        asset: Dict[str, Any],
        annotations: Iterable[Dict[str, Any]],
    ) -> Dict[str, Any]:
        annotation_rows = [
            annotation
            for annotation in annotations
            if isinstance(annotation, dict)
        ]
        issues: list[Dict[str, Any]] = []
        valid_annotation_count = 0
        invalid_annotation_count = 0

        for annotation in annotation_rows:
            annotation_issues = (
                self._annotation_issues(asset, annotation)
                if self.enabled
                else []
            )
            issues.extend(annotation_issues)
            if self._has_blocking_issue(annotation_issues):
                invalid_annotation_count += 1
            else:
                valid_annotation_count += 1

        return {
            "asset_id": str(asset.get("asset_id") or ""),
            "valid": invalid_annotation_count == 0,
            "annotation_count": len(annotation_rows),
            "valid_annotation_count": valid_annotation_count,
            "invalid_annotation_count": invalid_annotation_count,
            "blocking_issue_count": sum(
                1
                for issue in issues
                if str(issue.get("severity") or "").lower()
                in self.blocking_severities
            ),
            "issues": issues,
        }

    def summarize(
        self,
        evaluations: Iterable[Dict[str, Any]],
        *,
        total_assets: int,
        workspace_id: str | None,
    ) -> Dict[str, Any]:
        rows = list(evaluations)
        all_issues = [
            deepcopy(issue)
            for row in rows
            for issue in (row.get("issues") or [])
            if isinstance(issue, dict)
        ]
        blocking_issues = [
            issue
            for issue in all_issues
            if str(issue.get("severity") or "").lower()
            in self.blocking_severities
        ]
        issue_counts = Counter(
            str(issue.get("code") or "unknown")
            for issue in all_issues
        )
        return {
            "enabled": self.enabled,
            "workspace_id": workspace_id,
            "total_assets": int(total_assets),
            "annotated_assets": len(rows),
            "valid_assets": sum(1 for row in rows if row.get("valid") is True),
            "invalid_assets": sum(1 for row in rows if row.get("valid") is False),
            "annotation_count": sum(
                int(row.get("annotation_count") or 0) for row in rows
            ),
            "valid_annotation_count": sum(
                int(row.get("valid_annotation_count") or 0) for row in rows
            ),
            "invalid_annotation_count": sum(
                int(row.get("invalid_annotation_count") or 0) for row in rows
            ),
            "issue_count": len(all_issues),
            "blocking_issue_count": len(blocking_issues),
            "issue_counts": dict(sorted(issue_counts.items())),
            "issues": all_issues[:self.issue_limit],
            "issues_truncated": len(all_issues) > self.issue_limit,
        }

    def _annotation_issues(
        self,
        asset: Dict[str, Any],
        annotation: Dict[str, Any],
    ) -> list[Dict[str, Any]]:
        annotation_type = str(annotation.get("annotation_type") or "").strip()
        template = self.templates.get(annotation_type.lower())
        issues: list[Dict[str, Any]] = []
        payload = annotation.get("payload")

        if not isinstance(payload, dict):
            issues.append(
                self._issue(
                    asset,
                    annotation,
                    code="invalid_payload",
                    field="payload",
                    message="标注载荷必须是 JSON 对象。",
                )
            )
        elif template:
            issues.extend(
                self._template_issues(asset, annotation, template, payload)
            )
        elif self.require_non_empty_custom_payload and not payload:
            issues.append(
                self._issue(
                    asset,
                    annotation,
                    code="empty_custom_payload",
                    field="payload",
                    message=(
                        f"自定义标注类型 '{annotation_type}' 必须提供非空载荷。"
                    ),
                )
            )

        source = str(annotation.get("source") or "").strip().lower()
        if source in self.minimum_confidence_by_source:
            threshold = self.minimum_confidence_by_source[source]
            confidence = annotation.get("confidence")
            if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
                issues.append(
                    self._issue(
                        asset,
                        annotation,
                        code="missing_confidence",
                        field="confidence",
                        message=(
                            f"{source.upper()} 标注必须提供数值置信度。"
                        ),
                    )
                )
            elif float(confidence) < threshold:
                issues.append(
                    self._issue(
                        asset,
                        annotation,
                        code="low_confidence",
                        field="confidence",
                        message=(
                            f"{source.upper()} 标注置信度 "
                            f"{self._format_number(float(confidence))} 低于配置下限 "
                            f"{self._format_number(threshold)}。"
                        ),
                    )
                )
        return issues

    def _template_issues(
        self,
        asset: Dict[str, Any],
        annotation: Dict[str, Any],
        template: Dict[str, Any],
        payload: Dict[str, Any],
    ) -> list[Dict[str, Any]]:
        issues: list[Dict[str, Any]] = []
        asset_modality = str(asset.get("modality") or "").strip().lower()
        modalities = {
            str(item).strip().lower()
            for item in (template.get("modalities") or [])
            if str(item).strip()
        }
        if modalities and asset_modality not in modalities:
            issues.append(
                self._issue(
                    asset,
                    annotation,
                    code="modality_mismatch",
                    field="annotation_type",
                    message=(
                        f"标注类型 '{annotation.get('annotation_type')}' "
                        f"不适用于模态 '{asset_modality}'。"
                    ),
                )
            )

        for field in template.get("required_payload_fields") or []:
            field_name = str(field).strip()
            if field_name and self._is_empty(payload.get(field_name)):
                issues.append(
                    self._issue(
                        asset,
                        annotation,
                        code="required_field_empty",
                        field=f"payload.{field_name}",
                        message=(
                            f"标注载荷必填字段 '{field_name}' 不能为空。"
                        ),
                    )
                )
        return issues

    def _issue(
        self,
        asset: Dict[str, Any],
        annotation: Dict[str, Any],
        *,
        code: str,
        field: str,
        message: str,
    ) -> Dict[str, Any]:
        return {
            "asset_id": str(asset.get("asset_id") or ""),
            "annotation_id": annotation.get("id"),
            "annotation_type": str(annotation.get("annotation_type") or ""),
            "code": code,
            "severity": "error",
            "field": field,
            "message": message,
        }

    def _has_blocking_issue(self, issues: Iterable[Dict[str, Any]]) -> bool:
        return any(
            str(issue.get("severity") or "").lower()
            in self.blocking_severities
            for issue in issues
        )

    def _templates_by_type(self) -> Dict[str, Dict[str, Any]]:
        configured = self.config.get("assets.annotation_templates") or []
        if not isinstance(configured, list):
            raise ValueError("Configuration 'assets.annotation_templates' must be a list.")
        return {
            str(template.get("annotation_type") or "").strip().lower(): deepcopy(template)
            for template in configured
            if isinstance(template, dict)
            and str(template.get("annotation_type") or "").strip()
        }

    def _confidence_thresholds(self) -> Dict[str, float]:
        key = "annotation_quality.generic.minimum_confidence_by_source"
        configured = self.config.get(key)
        if not isinstance(configured, dict):
            raise ValueError(f"Configuration '{key}' must be a mapping.")
        resolved: Dict[str, float] = {}
        for source, value in configured.items():
            normalized_source = str(source).strip().lower()
            threshold = float(value)
            if not normalized_source or threshold < 0 or threshold > 1:
                raise ValueError(
                    f"Configuration '{key}' contains an invalid source or threshold."
                )
            resolved[normalized_source] = threshold
        return resolved

    def _required_bool(self, key: str) -> bool:
        value = self.config.get(key)
        if not isinstance(value, bool):
            raise ValueError(f"Configuration '{key}' must be a boolean.")
        return value

    def _required_list(self, key: str) -> list[Any]:
        value = self.config.get(key)
        if not isinstance(value, list):
            raise ValueError(f"Configuration '{key}' must be a list.")
        return value

    def _positive_int(self, key: str) -> int:
        value = self.config.get(key)
        if value is None or int(value) <= 0:
            raise ValueError(f"Configuration '{key}' must be a positive integer.")
        return int(value)

    @staticmethod
    def _is_empty(value: Any) -> bool:
        if value is None:
            return True
        if isinstance(value, str):
            return not value.strip()
        if isinstance(value, (list, tuple, set, dict)):
            return len(value) == 0
        return False

    @staticmethod
    def _format_number(value: float) -> str:
        return f"{value:g}"
