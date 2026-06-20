from __future__ import annotations

import json
from typing import Any, Dict, Optional


class AssetWorkspaceRepository:
    """Persistence boundary for data workspaces and asset memberships."""

    def __init__(self, db):
        self.db = db

    def create_workspace(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        from src.db.models import AssetWorkspaceModel

        with self.db.session_scope() as session:
            row = AssetWorkspaceModel(**payload)
            session.add(row)
            session.flush()
            return self._serialize_workspace(row)

    def get_workspace(self, workspace_id: str) -> Optional[Dict[str, Any]]:
        from src.db.models import AssetWorkspaceModel

        session = self.db.Session()
        try:
            row = (
                session.query(AssetWorkspaceModel)
                .filter(AssetWorkspaceModel.workspace_id == workspace_id)
                .first()
            )
            return self._serialize_workspace(row) if row else None
        finally:
            self.db.Session.remove()

    def list_workspaces(
        self,
        *,
        status: Optional[str] = None,
        limit: int,
        offset: int,
    ) -> Dict[str, Any]:
        from src.db.models import AssetWorkspaceModel

        session = self.db.Session()
        try:
            query = session.query(AssetWorkspaceModel)
            if status:
                query = query.filter(AssetWorkspaceModel.status == status)

            total = query.count()
            rows = (
                query.order_by(
                    AssetWorkspaceModel.created_at.desc(),
                    AssetWorkspaceModel.workspace_id.desc(),
                )
                .offset(offset)
                .limit(limit)
                .all()
            )
            return {
                "items": [self._serialize_workspace(row) for row in rows],
                "total": int(total),
            }
        finally:
            self.db.Session.remove()

    def add_asset_membership(
        self,
        *,
        workspace_id: str,
        asset_id: str,
        role: str,
    ) -> Optional[Dict[str, Any]]:
        from src.db.models import (
            AssetModel,
            AssetWorkspaceMembershipModel,
            AssetWorkspaceModel,
        )

        with self.db.session_scope() as session:
            workspace = (
                session.query(AssetWorkspaceModel)
                .filter(AssetWorkspaceModel.workspace_id == workspace_id)
                .first()
            )
            asset = session.get(AssetModel, asset_id)
            if not workspace or not asset:
                return None

            existing = (
                session.query(AssetWorkspaceMembershipModel)
                .filter(
                    AssetWorkspaceMembershipModel.workspace_id == workspace_id,
                    AssetWorkspaceMembershipModel.asset_id == asset_id,
                )
                .first()
            )
            if existing:
                return self._serialize_membership(existing)

            row = AssetWorkspaceMembershipModel(
                workspace_id=workspace_id,
                asset_id=asset_id,
                role=role,
            )
            session.add(row)
            session.flush()
            return self._serialize_membership(row)

    def list_asset_workspace_ids(self, asset_id: str) -> list[str]:
        from src.db.models import AssetWorkspaceMembershipModel

        session = self.db.Session()
        try:
            rows = (
                session.query(AssetWorkspaceMembershipModel.workspace_id)
                .filter(AssetWorkspaceMembershipModel.asset_id == asset_id)
                .order_by(AssetWorkspaceMembershipModel.workspace_id.asc())
                .all()
            )
            return [str(row[0]) for row in rows]
        finally:
            self.db.Session.remove()

    def _serialize_workspace(self, row) -> Dict[str, Any]:
        return {
            "workspace_id": row.workspace_id,
            "name": row.name,
            "description": row.description,
            "status": row.status,
            "metadata": self._load_json(row.metadata_json, {}),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def _serialize_membership(self, row) -> Dict[str, Any]:
        return {
            "workspace_id": row.workspace_id,
            "asset_id": row.asset_id,
            "role": row.role,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }

    def _load_json(self, value: str, default: Any) -> Any:
        try:
            return json.loads(value) if value else default
        except (TypeError, json.JSONDecodeError):
            return default
