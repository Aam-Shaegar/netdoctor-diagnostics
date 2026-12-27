import argparse
import os
import time
from datetime import timedelta
from pathlib import Path

import psycopg
import psycopg_pool

from .database import Database, configured_dsn
from .domain import PartnerFault
from .partner import PartnerHTTP
from .service import utc
from .service.dispatch import Dispatcher


def run() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--reconcile", action="store_true")
    args = parser.parse_args()
    file = os.environ.get("ND_PARTNERS_FILE")
    partner = PartnerHTTP.load(Path(file) if file else None)
    database = Database(configured_dsn(), capacity=2)
    database.start()
    try:
        if not database.ready():
            raise SystemExit("Для очереди нужна готовая к записи база текущей версии")
        worker = Dispatcher(database, partner)
        if args.reconcile:
            if not partner.organizations():
                raise SystemExit("Нет настроенной системы заявок")
            for slug in partner.organizations():
                print(worker.reconcile(slug, utc() - timedelta(days=14)))
            return
        purge_at = 0.0
        while True:
            if time.monotonic() >= purge_at:
                with database.transaction() as tx:
                    removed = tx.purge(utc())
                    tx.refresh_health()
                print("Удалено истёкших квитанций", removed, flush=True)
                purge_at = time.monotonic() + 60
            outcomes = [worker.step(slug) for slug in partner.organizations()]
            if args.once:
                print("Обработано", sum(x == "delivered" for x in outcomes))
                return
            time.sleep(0.1 if "delivered" in outcomes else 2)
    except PartnerFault as exc:
        raise SystemExit("Сверка остановлена, проверьте интеграцию. " + exc.code) from None
    finally:
        database.close()


def main() -> None:
    try:
        run()
    except (psycopg.Error, psycopg_pool.PoolTimeout, psycopg_pool.TooManyRequests):
        raise SystemExit("База очереди недоступна. Проверьте подключение и схему") from None
    except (ValueError, OSError, KeyError):
        raise SystemExit("Проверьте настройки и права обработчика") from None


if __name__ == "__main__":
    main()
