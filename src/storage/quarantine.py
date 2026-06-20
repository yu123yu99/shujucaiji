import datetime
import json
import logging
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from src.config.config_manager import ConfigManager


logger = logging.getLogger(__name__)
_audit_lock = threading.Lock()


class QuarantineManager:
    def __init__(self, config: ConfigManager):
        self._config = config
        self._enabled = bool(config.get("storage.cleanup.quarantine.enabled"))
        self._quarantine_dir = Path(config.get("storage.cleanup.quarantine.dir")).resolve()
        self._audit_log = Path(config.get("storage.cleanup.quarantine.audit_log")).resolve()
        self._retention_seconds = float(
            config.get("storage.cleanup.quarantine.retention_seconds")
        )
        root_keys = config.get("storage.cleanup.quarantine.managed_root_keys") or []
        self._managed_roots = [
            Path(value).resolve()
            for key in root_keys
            if (value := config.get(key))
        ]

    def quarantine(self, path: os.PathLike | str, *, reason: str) -> Path:
        source = Path(path).resolve()
        if not source.exists():
            raise FileNotFoundError(source)
        if not self._is_managed(source):
            raise ValueError("Cleanup target is outside managed storage roots.")

        if self._enabled:
            date_bucket = datetime.datetime.utcnow().strftime("%Y-%m-%d")
            destination_dir = self._quarantine_dir / date_bucket / uuid.uuid4().hex
            destination_dir.mkdir(parents=True, exist_ok=False)
            destination = destination_dir / source.name
            shutil.move(str(source), str(destination))
            os.utime(destination_dir, None)
            action = "quarantine"
        else:
            destination = source
            if source.is_dir():
                shutil.rmtree(source)
            else:
                source.unlink()
            action = "delete"

        self._write_audit(
            action=action,
            source=source,
            destination=destination if self._enabled else None,
            reason=reason,
        )
        logger.info(
            "Cleanup %s: %s (%s)",
            action,
            source,
            reason,
        )
        return destination

    def purge_expired(self, *, now: float = None) -> int:
        if not self._enabled or not self._quarantine_dir.exists():
            return 0

        current_time = now if now is not None else time.time()
        purged = 0
        for date_dir in list(self._quarantine_dir.iterdir()):
            if not date_dir.is_dir():
                continue
            for entry_dir in list(date_dir.iterdir()):
                if not entry_dir.is_dir():
                    continue
                entries = list(entry_dir.iterdir())
                if not entries:
                    entry_dir.rmdir()
                    continue
                artifact = entries[0]
                if current_time - entry_dir.stat().st_mtime <= self._retention_seconds:
                    continue
                if artifact.is_dir():
                    shutil.rmtree(artifact)
                else:
                    artifact.unlink()
                entry_dir.rmdir()
                self._write_audit(
                    action="purge",
                    source=artifact,
                    destination=None,
                    reason="quarantine_retention_expired",
                )
                purged += 1
            if date_dir.exists() and not any(date_dir.iterdir()):
                date_dir.rmdir()
        return purged

    def _is_managed(self, path: Path) -> bool:
        for root in self._managed_roots:
            try:
                path.relative_to(root)
                return True
            except ValueError:
                continue
        return False

    def _write_audit(
        self,
        *,
        action: str,
        source: Path,
        destination: Path | None,
        reason: str,
    ) -> None:
        payload = {
            "timestamp": datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z",
            "action": action,
            "reason": reason,
            "source": str(source),
            "destination": str(destination) if destination else None,
        }
        self._audit_log.parent.mkdir(parents=True, exist_ok=True)
        with _audit_lock:
            with open(self._audit_log, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
