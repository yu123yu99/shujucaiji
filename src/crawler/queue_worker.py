import threading
from typing import Callable, Optional


class CrawlerQueueWorker:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._media_type: Optional[str] = None
        self._batch_id: Optional[str] = None
        self._limit = 1
        self._poll_interval_seconds = 2.0
        self._total_executed = 0
        self._total_failed = 0
        self._last_result: dict = {}
        self._last_error = ""

    def start(
        self,
        execute_once: Callable[..., dict],
        *,
        media_type: Optional[str] = None,
        batch_id: Optional[str] = None,
        limit: int = 1,
        poll_interval_seconds: float = 2.0,
    ) -> dict:
        with self._lock:
            if self.is_running():
                already_running = True
            else:
                already_running = False
                self._stop_event.clear()
                self._media_type = media_type
                self._batch_id = batch_id
                self._limit = max(1, int(limit or 1))
                self._poll_interval_seconds = max(0.01, float(poll_interval_seconds or 2.0))
                self._total_executed = 0
                self._total_failed = 0
                self._last_result = {}
                self._last_error = ""
                self._thread = threading.Thread(
                    target=self._run_loop,
                    args=(execute_once,),
                    daemon=True,
                    name="CrawlerQueueWorker",
                )
                self._thread.start()
        status = self.status()
        status["started"] = not already_running
        return status

    def stop(self, *, timeout: float = 5.0) -> dict:
        thread = None
        with self._lock:
            thread = self._thread
            self._stop_event.set()
        if thread and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            if self._thread and not self._thread.is_alive():
                self._thread = None
        return self.status()

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def status(self) -> dict:
        with self._lock:
            return {
                "running": self.is_running(),
                "media_type": self._media_type,
                "batch_id": self._batch_id,
                "limit": self._limit,
                "poll_interval_seconds": self._poll_interval_seconds,
                "total_executed": self._total_executed,
                "total_failed": self._total_failed,
                "last_result": self._last_result,
                "last_error": self._last_error,
            }

    def _run_loop(self, execute_once: Callable[..., dict]) -> None:
        while not self._stop_event.is_set():
            try:
                result = execute_once(
                    media_type=self._media_type,
                    batch_id=self._batch_id,
                    limit=self._limit,
                )
                executed_count = int(result.get("executed_count") or 0)
                failed_count = int(result.get("failed_count") or 0)
                with self._lock:
                    self._last_result = result
                    self._last_error = ""
                    self._total_executed += executed_count
                    self._total_failed += failed_count
                if executed_count <= 0:
                    self._stop_event.wait(self._poll_interval_seconds)
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                self._stop_event.wait(self._poll_interval_seconds)
