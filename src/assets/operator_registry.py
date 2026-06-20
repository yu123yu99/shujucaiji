from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Iterable, Optional

from jsonschema import ValidationError, validators
from jsonschema.exceptions import SchemaError

from src.assets.catalog import AssetValidationError


class ProcessingOperatorRegistry:
    """Configuration-backed catalog and validation boundary for processing operators."""

    def __init__(self, config: Any):
        self.config = config

    def list_operators(
        self,
        *,
        modality: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized_modality = self._optional_text(modality)
        items = [
            operator
            for operator in self._operators()
            if operator["enabled"]
            and (
                normalized_modality is None
                or normalized_modality in operator["input_modalities"]
            )
        ]
        items.sort(key=lambda item: (item["category"], item["name"]))
        return {
            "items": items,
            "count": len(items),
            "modality": normalized_modality,
            "allow_unregistered": self._allow_unregistered(),
        }

    def resolve_operation(
        self,
        *,
        modality: Any,
        operation: Dict[str, Any],
    ) -> Dict[str, Any]:
        name = self._required_text(operation.get("name"), "operator name")
        requested_version = self._optional_text(operation.get("version"))
        parameters = operation.get("parameters") or {}
        if not isinstance(parameters, dict):
            raise AssetValidationError("Processing parameters must be a JSON object.")

        operator = self._operator_by_name(name)
        if not operator:
            if self._allow_unregistered():
                return {
                    "name": name,
                    "version": requested_version,
                    "parameters": deepcopy(parameters),
                    "registered": False,
                }
            raise AssetValidationError(
                f"Processing operator '{name}' is not registered or is disabled."
            )

        normalized_modality = self._required_text(modality, "asset modality").lower()
        if normalized_modality not in operator["input_modalities"]:
            raise AssetValidationError(
                f"Processing operator '{name}' does not support asset modality "
                f"'{normalized_modality}'."
            )
        if requested_version and requested_version != operator["version"]:
            raise AssetValidationError(
                f"Processing operator '{name}' requires version "
                f"'{operator['version']}', not '{requested_version}'."
            )

        resolved_parameters = _apply_schema_defaults(
            operator["parameter_schema"],
            parameters,
        )
        self._validate_parameters(
            operator_name=name,
            schema=operator["parameter_schema"],
            parameters=resolved_parameters,
        )
        return {
            "name": name,
            "version": operator["version"],
            "parameters": resolved_parameters,
            "registered": True,
        }

    def _operator_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        return next(
            (
                operator
                for operator in self._operators()
                if operator["enabled"] and operator["name"] == name
            ),
            None,
        )

    def _operators(self) -> list[Dict[str, Any]]:
        configured = self._required_config(
            "assets.processing_operator_registry.operators"
        )
        if not isinstance(configured, list):
            raise RuntimeError(
                "assets.processing_operator_registry.operators must be a list."
            )

        operators: list[Dict[str, Any]] = []
        seen_names: set[str] = set()
        for raw in configured:
            if not isinstance(raw, dict):
                raise RuntimeError("Each processing operator must be an object.")
            operator = self._normalize_operator(raw)
            if operator["name"] in seen_names:
                raise RuntimeError(
                    f"Duplicate processing operator '{operator['name']}'."
                )
            seen_names.add(operator["name"])
            operators.append(operator)
        return operators

    def _normalize_operator(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        name = self._required_text(raw.get("name"), "operator name")
        version = self._required_text(raw.get("version"), "operator version")
        input_modalities = self._text_list(
            raw.get("input_modalities"),
            "operator input_modalities",
        )
        output_modalities = self._text_list(
            raw.get("output_modalities"),
            "operator output_modalities",
        )
        schema = deepcopy(raw.get("parameter_schema") or {"type": "object"})
        if not isinstance(schema, dict):
            raise RuntimeError(
                f"Processing operator '{name}' parameter_schema must be an object."
            )
        try:
            validators.validator_for(schema).check_schema(schema)
        except SchemaError as exc:
            raise RuntimeError(
                f"Processing operator '{name}' has an invalid parameter schema: "
                f"{exc.message}"
            ) from exc

        return {
            "name": name,
            "version": version,
            "label": self._required_text(raw.get("label"), "operator label"),
            "description": self._optional_text(raw.get("description")) or "",
            "category": self._optional_text(raw.get("category")) or "general",
            "input_modalities": input_modalities,
            "output_modalities": output_modalities,
            "enabled": bool(raw.get("enabled", True)),
            "parameter_schema": schema,
            "parameter_defaults": _schema_defaults(schema),
        }

    def _validate_parameters(
        self,
        *,
        operator_name: str,
        schema: Dict[str, Any],
        parameters: Dict[str, Any],
    ) -> None:
        validator_class = validators.validator_for(schema)
        validator = validator_class(schema)
        errors = sorted(
            validator.iter_errors(parameters),
            key=lambda error: list(error.absolute_path),
        )
        if not errors:
            return
        error: ValidationError = errors[0]
        path = ".".join(str(part) for part in error.absolute_path)
        location = f" at '{path}'" if path else ""
        raise AssetValidationError(
            f"Processing parameters for operator '{operator_name}' are invalid"
            f"{location}: {error.message}"
        )

    def _allow_unregistered(self) -> bool:
        return bool(
            self._required_config(
                "assets.processing_operator_registry.allow_unregistered"
            )
        )

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise RuntimeError(f"Missing required configuration: {key}")
        return value

    @staticmethod
    def _required_text(value: Any, label: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise AssetValidationError(f"{label} is required.")
        return text

    @staticmethod
    def _optional_text(value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None

    @staticmethod
    def _text_list(value: Any, label: str) -> list[str]:
        if not isinstance(value, list) or not value:
            raise RuntimeError(f"{label} must be a non-empty list.")
        normalized = [
            str(item).strip().lower()
            for item in value
            if str(item).strip()
        ]
        if not normalized:
            raise RuntimeError(f"{label} must contain at least one value.")
        return list(dict.fromkeys(normalized))


def _schema_defaults(schema: Dict[str, Any]) -> Dict[str, Any]:
    defaults = _collect_default(schema)
    return defaults if isinstance(defaults, dict) else {}


def _apply_schema_defaults(
    schema: Dict[str, Any],
    value: Dict[str, Any],
) -> Dict[str, Any]:
    resolved = deepcopy(value)
    _merge_defaults(resolved, _schema_defaults(schema))
    return resolved


def _collect_default(schema: Dict[str, Any]) -> Any:
    if "default" in schema:
        return deepcopy(schema["default"])
    if schema.get("type") != "object":
        return None
    defaults: Dict[str, Any] = {}
    for name, child_schema in (schema.get("properties") or {}).items():
        if not isinstance(child_schema, dict):
            continue
        child_default = _collect_default(child_schema)
        if child_default is not None:
            defaults[name] = child_default
    return defaults or None


def _merge_defaults(target: Dict[str, Any], defaults: Dict[str, Any]) -> None:
    for key, default_value in defaults.items():
        if key not in target:
            target[key] = deepcopy(default_value)
        elif isinstance(target[key], dict) and isinstance(default_value, dict):
            _merge_defaults(target[key], default_value)
