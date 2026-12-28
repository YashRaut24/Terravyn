import logging
import signal
import threading

from backend.models import (
    close_mongo_client,
    ensure_indexes,
    get_default_database,
    get_mongo_client,
    purge_expired_analyses,
    recover_stale_analyses,
)
from backend.config.observability import init_sentry
from backend.services.job_queue import AnalysisQueueWorker
from backend.services import AnalysisEventBroker, execute_analysis

logger = logging.getLogger(__name__)


def main() -> None:
    """Run a standalone durable Terravyn analysis queue worker."""
    logging.basicConfig(level=logging.INFO)
    init_sentry(service="worker")
    db_client = get_mongo_client()
    db_client.admin.command("ping")
    database = get_default_database()
    ensure_indexes(database)
    purge_expired_analyses(database)
    recovered = recover_stale_analyses(database)
    if recovered:
        logger.info("Re-queued %d interrupted analysis run(s)", recovered)

    broker = AnalysisEventBroker(db=database)
    stop_event = threading.Event()

    def run_job(analysis_id: str) -> str:
        result = execute_analysis(analysis_id, database, broker)
        return result.status if result is not None else "failed"

    def notify_max_attempts(analysis_id: str) -> None:
        broker.publish(
            analysis_id,
            "error",
            {
                "id": analysis_id,
                "status": "failed",
                "error_code": "MAX_ATTEMPTS_EXCEEDED",
                "error": "Analysis interrupted too many times and could not be resumed.",
            },
        )

    worker = AnalysisQueueWorker(
        database,
        run_job,
        on_max_attempts_exceeded=notify_max_attempts,
    )

    def handle_signal(_signum: int, _frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    logger.info("Starting standalone Terravyn worker %s", worker.worker_id)
    worker.start()
    try:
        while not stop_event.wait(1.0):
            pass
    finally:
        worker.stop()
        close_mongo_client()


if __name__ == "__main__":
    main()
