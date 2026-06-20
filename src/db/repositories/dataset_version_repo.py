import datetime
import json
from copy import deepcopy
from typing import Any, Dict, Optional


class DatasetVersionRepository:
    """Persistence boundary for relational dataset version snapshots."""

    def __init__(self, db):
        self.db = db

    def upsert_version(self, version: Dict[str, Any]) -> Dict[str, Any]:
        from src.db.models import DatasetVersionAssetModel, DatasetVersionModel

        version_id = str(version["version_id"])
        payload_json = self._dump_json(version)
        summary = deepcopy(version.get("summary") or {})
        artifacts = deepcopy(version.get("artifacts") or {})
        readiness = deepcopy(version.get("readiness") or {})
        lineage = deepcopy(version.get("lineage") or {})
        export_artifact = deepcopy(artifacts.get("export") or {})
        samples = [
            sample
            for sample in version.get("samples") or []
            if isinstance(sample, dict)
        ]

        with self.db.session_scope() as session:
            row = session.get(DatasetVersionModel, version_id)
            if row is None:
                row = DatasetVersionModel(version_id=version_id)
                session.add(row)

            row.name = str(version.get("name") or "")
            row.description = str(version.get("description") or "")
            row.source_type = str(
                version.get("source_type")
                or ("pipeline" if version.get("source_task_id") else "current_dataset")
            )
            row.workspace_id = self._optional_text(version.get("workspace_id"))
            row.status = str(version.get("status") or "unknown")
            row.training_ready = 1 if version.get("training_ready") else 0
            row.source_task_id = self._optional_text(version.get("source_task_id"))
            row.source_manifest_key = self._optional_text(
                version.get("source_manifest_key")
            )
            row.export_format = self._optional_text(
                export_artifact.get("format") or summary.get("export_format")
            )
            row.export_path = self._optional_text(export_artifact.get("path"))
            row.version_path = self._optional_text(version.get("version_path"))
            row.sample_count = self._safe_int(
                summary.get("sample_count"),
                len(samples),
            )
            row.annotation_count = self._annotation_count(samples)
            row.readiness_json = self._dump_json(readiness)
            row.summary_json = self._dump_json(summary)
            row.artifacts_json = self._dump_json(artifacts)
            row.lineage_json = self._dump_json(lineage)
            row.payload_json = payload_json
            row.created_at = self._parse_datetime(version.get("created_at"))
            row.updated_at = self._parse_datetime(version.get("updated_at"))

            session.flush()
            session.query(DatasetVersionAssetModel).filter_by(
                version_id=version_id,
            ).delete(synchronize_session=False)
            for ordinal, sample in enumerate(samples):
                session.add(
                    DatasetVersionAssetModel(
                        version_id=version_id,
                        asset_id=self._existing_asset_id(session, sample.get("asset_id")),
                        image_id=self._existing_image_id(session, sample.get("image_id")),
                        source_ref=self._source_ref(sample),
                        name=self._optional_text(
                            sample.get("name") or sample.get("filename")
                        ),
                        uri=self._optional_text(
                            sample.get("uri") or sample.get("local_path")
                        ),
                        modality=str(
                            sample.get("modality")
                            or ("image" if sample.get("image_id") is not None else "binary")
                        ),
                        status=self._optional_text(sample.get("status")),
                        ordinal=ordinal,
                        annotation_count=self._sample_annotation_count(sample),
                        labels_json=self._dump_json(self._text_list(sample.get("labels"))),
                        annotation_types_json=self._dump_json(
                            self._text_list(sample.get("annotation_types"))
                        ),
                        sample_json=self._dump_json(sample),
                    )
                )
            session.flush()
            return self._load_payload(row.payload_json)

    def get_version(self, version_id: str) -> Optional[Dict[str, Any]]:
        from src.db.models import DatasetVersionModel

        session = self.db.Session()
        try:
            row = session.get(DatasetVersionModel, version_id)
            if row is None:
                return None
            return self._load_payload(row.payload_json)
        finally:
            self.db.Session.remove()

    def list_versions(self, *, workspace_id: Optional[str] = None) -> list[Dict[str, Any]]:
        from src.db.models import DatasetVersionModel

        session = self.db.Session()
        try:
            query = session.query(DatasetVersionModel)
            if workspace_id:
                query = query.filter(DatasetVersionModel.workspace_id == workspace_id)
            rows = query.order_by(
                DatasetVersionModel.created_at.desc(),
                DatasetVersionModel.version_id.desc(),
            ).all()
            return [self._load_payload(row.payload_json) for row in rows]
        finally:
            self.db.Session.remove()

    def _annotation_count(self, samples: list[Dict[str, Any]]) -> int:
        return sum(self._sample_annotation_count(sample) for sample in samples)

    def _sample_annotation_count(self, sample: Dict[str, Any]) -> int:
        annotations = sample.get("annotations")
        if isinstance(annotations, list) and annotations:
            return len([item for item in annotations if isinstance(item, dict)])
        return self._safe_int(sample.get("annotation_count"), 0)

    def _safe_int(self, value: Any, default: int) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _existing_asset_id(self, session, value: Any) -> Optional[str]:
        asset_id = self._optional_text(value)
        if not asset_id:
            return None
        from src.db.models import AssetModel

        return asset_id if session.get(AssetModel, asset_id) is not None else None

    def _existing_image_id(self, session, value: Any) -> Optional[int]:
        try:
            image_id = int(value)
        except (TypeError, ValueError):
            return None
        from src.db.models import ImageModel

        return image_id if session.get(ImageModel, image_id) is not None else None

    def _source_ref(self, sample: Dict[str, Any]) -> Optional[str]:
        for key in ("source_ref", "asset_id", "image_id"):
            text = self._optional_text(sample.get(key))
            if text:
                return text
        return None

    def _parse_datetime(self, value: Any) -> datetime.datetime:
        if isinstance(value, datetime.datetime):
            parsed = value
        else:
            text = str(value or "").strip()
            if not text:
                return datetime.datetime.utcnow()
            if text.endswith("Z"):
                text = f"{text[:-1]}+00:00"
            try:
                parsed = datetime.datetime.fromisoformat(text)
            except ValueError:
                return datetime.datetime.utcnow()
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return parsed

    def _optional_text(self, value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None

    def _text_list(self, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple, set)):
            return [
                str(item).strip()
                for item in value
                if str(item or "").strip()
            ]
        text = str(value).strip()
        return [text] if text else []

    def _dump_json(self, value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    def _load_payload(self, value: str) -> Dict[str, Any]:
        try:
            payload = json.loads(value or "{}")
        except (TypeError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}
