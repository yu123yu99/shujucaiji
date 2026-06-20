import json
from typing import Any, Dict, Optional

from sqlalchemy import func

from src.assets.storage_quality import with_storage_quality


class AssetRepository:
    """Persistence boundary for generic assets and their annotation documents."""

    def __init__(self, db):
        self.db = db

    def create_asset(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        from src.db.models import AssetModel

        with self.db.session_scope() as session:
            existing = session.query(AssetModel).filter_by(uri_hash=payload["uri_hash"]).first()
            if existing:
                return self._serialize_asset(existing, session)

            existing = session.get(AssetModel, payload["asset_id"])
            if existing:
                for key, value in payload.items():
                    if key == "asset_id":
                        continue
                    setattr(existing, key, value)
                session.flush()
                return self._serialize_asset(existing, session)

            row = AssetModel(**payload)
            session.add(row)
            session.flush()
            return self._serialize_asset(row, session)

    def get_asset(self, asset_id: str) -> Optional[Dict[str, Any]]:
        from src.db.models import AssetModel

        session = self.db.Session()
        try:
            row = session.get(AssetModel, asset_id)
            return self._serialize_asset(row, session) if row else None
        finally:
            self.db.Session.remove()

    def update_asset_status(
        self,
        asset_id: str,
        status: str,
    ) -> Optional[Dict[str, Any]]:
        from src.db.models import AssetModel

        with self.db.session_scope() as session:
            row = session.get(AssetModel, asset_id)
            if not row:
                return None
            row.status = status
            session.flush()
            return self._serialize_asset(row, session)

    def list_asset_children(self, parent_asset_id: str) -> list[Dict[str, Any]]:
        from src.db.models import AssetModel

        session = self.db.Session()
        try:
            rows = (
                session.query(AssetModel)
                .filter(AssetModel.parent_asset_id == parent_asset_id)
                .order_by(AssetModel.created_at.asc(), AssetModel.asset_id.asc())
                .all()
            )
            return [self._serialize_asset(row, session) for row in rows]
        finally:
            self.db.Session.remove()

    def summarize_assets(self, *, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        from src.db.models import AssetModel, AssetWorkspaceMembershipModel

        session = self.db.Session()
        try:
            query = session.query(AssetModel)
            if workspace_id:
                query = query.join(
                    AssetWorkspaceMembershipModel,
                    AssetWorkspaceMembershipModel.asset_id == AssetModel.asset_id,
                ).filter(AssetWorkspaceMembershipModel.workspace_id == workspace_id)

            total = query.with_entities(func.count(AssetModel.asset_id)).scalar() or 0
            modality_rows = query.with_entities(
                AssetModel.modality,
                func.count(AssetModel.asset_id),
            ).group_by(AssetModel.modality).all()
            status_rows = query.with_entities(
                AssetModel.status,
                func.count(AssetModel.asset_id),
            ).group_by(AssetModel.status).all()
            return {
                "total": int(total),
                "modality_distribution": {
                    str(modality): int(count)
                    for modality, count in modality_rows
                },
                "status_distribution": {
                    str(status): int(count)
                    for status, count in status_rows
                },
            }
        finally:
            self.db.Session.remove()

    def list_assets(
        self,
        *,
        modality: Optional[str] = None,
        status: Optional[str] = None,
        limit: int,
        offset: int,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        from src.db.models import AssetModel, AssetWorkspaceMembershipModel

        session = self.db.Session()
        try:
            query = session.query(AssetModel)
            if workspace_id:
                query = query.join(
                    AssetWorkspaceMembershipModel,
                    AssetWorkspaceMembershipModel.asset_id == AssetModel.asset_id,
                ).filter(AssetWorkspaceMembershipModel.workspace_id == workspace_id)
            if modality:
                query = query.filter(AssetModel.modality == modality)
            if status:
                query = query.filter(AssetModel.status == status)

            total = query.count()
            rows = (
                query.order_by(AssetModel.created_at.desc(), AssetModel.asset_id.desc())
                .offset(offset)
                .limit(limit)
                .all()
            )
            return {
                "items": [self._serialize_asset(row, session) for row in rows],
                "total": total,
            }
        finally:
            self.db.Session.remove()

    def add_asset_annotation(
        self,
        asset_id: str,
        payload: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        from src.db.models import AssetAnnotationModel, AssetModel

        with self.db.session_scope() as session:
            asset = session.get(AssetModel, asset_id)
            if not asset:
                return None

            annotation_type = payload["annotation_type"]
            latest_version = session.query(func.max(AssetAnnotationModel.version)).filter_by(
                asset_id=asset_id,
                annotation_type=annotation_type,
            ).scalar()
            row = AssetAnnotationModel(
                asset_id=asset_id,
                annotation_type=annotation_type,
                label=payload.get("label"),
                payload_json=payload["payload_json"],
                source=payload["source"],
                confidence=payload.get("confidence"),
                version=int(latest_version or 0) + 1,
            )
            session.add(row)
            asset.status = payload["asset_status"]
            session.flush()
            return self._serialize_annotation(row)

    def get_asset_annotations(
        self,
        asset_id: str,
        *,
        annotation_type: Optional[str] = None,
        latest_only: bool = True,
    ) -> list[Dict[str, Any]]:
        from src.db.models import AssetAnnotationModel

        session = self.db.Session()
        try:
            query = session.query(AssetAnnotationModel).filter_by(asset_id=asset_id)
            if annotation_type:
                query = query.filter(AssetAnnotationModel.annotation_type == annotation_type)
            rows = query.order_by(
                AssetAnnotationModel.version.desc(),
                AssetAnnotationModel.id.desc(),
            ).all()

            if latest_only:
                latest_by_type: Dict[str, Any] = {}
                for row in rows:
                    latest_by_type.setdefault(row.annotation_type, row)
                rows = list(latest_by_type.values())

            return [self._serialize_annotation(row) for row in rows]
        finally:
            self.db.Session.remove()

    def add_asset_annotations_batch(
        self,
        items: list[Dict[str, Any]],
    ) -> Dict[str, Any]:
        from src.db.models import AssetAnnotationModel, AssetModel

        with self.db.session_scope() as session:
            asset_ids = list(dict.fromkeys(item["asset_id"] for item in items))
            assets = session.query(AssetModel).filter(
                AssetModel.asset_id.in_(asset_ids)
            ).all()
            assets_by_id = {asset.asset_id: asset for asset in assets}
            missing_asset_ids = [
                asset_id for asset_id in asset_ids if asset_id not in assets_by_id
            ]
            if missing_asset_ids:
                return {
                    "annotations": [],
                    "missing_asset_ids": missing_asset_ids,
                }

            versions: Dict[tuple[str, str], int] = {}
            rows = []
            for item in items:
                asset_id = item["asset_id"]
                annotation_type = item["annotation_type"]
                version_key = (asset_id, annotation_type)
                if version_key not in versions:
                    latest_version = session.query(
                        func.max(AssetAnnotationModel.version)
                    ).filter_by(
                        asset_id=asset_id,
                        annotation_type=annotation_type,
                    ).scalar()
                    versions[version_key] = int(latest_version or 0)
                versions[version_key] += 1
                row = AssetAnnotationModel(
                    asset_id=asset_id,
                    annotation_type=annotation_type,
                    label=item.get("label"),
                    payload_json=item["payload_json"],
                    source=item["source"],
                    confidence=item.get("confidence"),
                    version=versions[version_key],
                )
                rows.append(row)
                session.add(row)
                assets_by_id[asset_id].status = item["asset_status"]

            session.flush()
            return {
                "annotations": [
                    self._serialize_annotation(row) for row in rows
                ],
                "missing_asset_ids": [],
            }

    def _serialize_asset(self, row, session=None) -> Dict[str, Any]:
        workspace_ids = []
        if session is not None:
            workspace_ids = self._workspace_ids_for_asset(session, row.asset_id)
        metadata = self._load_json(row.metadata_json, {})
        legacy_ref = (
            metadata.get("legacy_ref")
            if isinstance(metadata, dict)
            else None
        )
        return with_storage_quality({
            "asset_id": row.asset_id,
            "name": row.name,
            "uri": row.uri,
            "modality": row.modality,
            "mime_type": row.mime_type,
            "status": row.status,
            "source_type": row.source_type,
            "source_ref": row.source_ref,
            "parent_asset_id": row.parent_asset_id,
            "checksum": row.checksum,
            "size_bytes": row.size_bytes,
            "metadata": metadata,
            "workspace_ids": workspace_ids,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "legacy_ref": legacy_ref,
        })

    def _serialize_annotation(self, row) -> Dict[str, Any]:
        return {
            "id": row.id,
            "asset_id": row.asset_id,
            "annotation_type": row.annotation_type,
            "label": row.label,
            "payload": self._load_json(row.payload_json, {}),
            "source": row.source,
            "confidence": row.confidence,
            "version": row.version,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def _load_json(self, value: str, default: Any) -> Any:
        try:
            return json.loads(value) if value else default
        except (TypeError, json.JSONDecodeError):
            return default

    def _workspace_ids_for_asset(self, session, asset_id: str) -> list[str]:
        from src.db.models import AssetWorkspaceMembershipModel

        rows = (
            session.query(AssetWorkspaceMembershipModel.workspace_id)
            .filter(AssetWorkspaceMembershipModel.asset_id == asset_id)
            .order_by(AssetWorkspaceMembershipModel.workspace_id.asc())
            .all()
        )
        return [str(row[0]) for row in rows]
