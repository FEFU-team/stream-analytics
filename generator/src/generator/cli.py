import argparse
import logging
import signal
from threading import Event

from .config import get_settings
from .control import ControlServer, GeneratorStatus
from .generation.anomalies import AnomalyPolicy
from .generation.catalog import PlayerCatalog
from .generation.combat import BatchGenerator
from .repository.in_memory import InMemoryRepository
from .retry import RetryPolicy
from .service.generator import GeneratorService


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MMORPG telemetry generator")
    parser.add_argument("--repository", choices=("in-memory", "clickhouse"), default="in-memory")
    parser.add_argument("--once", action="store_true", help="Write at most one historical batch")
    args = parser.parse_args(argv)
    settings = get_settings()
    g = settings.generator
    logging.basicConfig(level=g.log_level)
    stop = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    if args.repository == "clickhouse":
        from clickhouse_connect.driver.exceptions import OperationalError
        from .repository.clickhouse import ClickHouseRepository

        repository = ClickHouseRepository(settings.clickhouse)
        retry = RetryPolicy(stop, (OperationalError, OSError))
    else:
        repository = InMemoryRepository()
        retry = RetryPolicy(stop)

    status = GeneratorStatus(g.batch_size)
    catalog = PlayerCatalog(g.player_count)
    policy = AnomalyPolicy(g.anomaly_probability, strength=g.anomaly_strength)
    batch = BatchGenerator(catalog, g.seed, policy, seasonal_volume=g.seasonal_volume)
    service = GeneratorService(settings=g, batch_generator=batch, repository=repository,
                               retry=retry, stop_event=stop, status=status)
    logging.info("Repository: %s, players: %d", args.repository, len(catalog.players))
    control = None
    try:
        if g.control_port:
            control = ControlServer(status, g.control_host, g.control_port, stop).start()
        if args.once:
            service.run_once()
        else:
            service.run()
    except InterruptedError:
        if not stop.is_set():
            raise
    finally:
        if control:
            control.stop()
        repository.close()
    return 0
