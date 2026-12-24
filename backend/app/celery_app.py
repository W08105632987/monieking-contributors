"""
Celery app for MonieKing's scheduled jobs — first real use of the
celery/redis dependencies that were already in requirements.txt but never
wired up. Currently powers the deferred Food Card pricing mechanic:
  - The day before a change takes effect: notify all customers of tomorrow's rate change
  - The day a change takes effect (the company year-start, set by a director): apply the scheduled rate change

Run alongside the API in deployment:
  celery -A app.celery_app worker --loglevel=info
  celery -A app.celery_app beat --loglevel=info
"""
import os

# Must run before app.core.config / app.core.database are imported: Celery jobs use no idle connection pool.
os.environ.setdefault("DB_USE_NULL_POOL", "1")

from celery import Celery
from celery.schedules import crontab
from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "monieking",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks.pricing", "app.tasks.health_monitor", "app.tasks.verification_purge", "app.tasks.job_expiry", "app.tasks.provider_poll", "app.tasks.food_conversion", "app.tasks.bill_resolver", "app.tasks.vtu_sync", "app.tasks.funds_watch", "app.tasks.log_retention", "app.tasks.bill_recon", "app.tasks.supplier_probe", "app.tasks.groups_daily", "app.tasks.fund_guard"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
)

celery_app.conf.beat_schedule = {
    "notify-pending-rate-changes-daily": {
        "task": "app.tasks.pricing.notify_pending_rate_changes",
        # 06:00 UTC every day. A change takes effect on the company year-start (set by a director, not a fixed
        # date), so this checks daily and only acts on a change that takes effect today or tomorrow: it gives the
        # notification a full day of visibility before the change takes effect at midnight.
        "schedule": crontab(hour=6, minute=0),
    },
    "apply-pending-rate-changes-daily": {
        "task": "app.tasks.pricing.apply_pending_rate_changes",
        # 00:05 UTC every day, just after midnight: applies any change whose effective date has arrived
        # (or passed, if a run was missed). It only ever acts once per change.
        "schedule": crontab(hour=0, minute=5),
    },
    "system-health-check": {
        "task": "app.tasks.health_monitor.run_health_checks",
        # Every 3 minutes — frequent enough to catch an outage quickly
        # without hammering the database/external providers with
        # constant reachability pings. Alert cooldown (see
        # HEALTH_CHECK_ALERT_COOLDOWN_MINUTES) is what actually stops
        # this from re-sending SMS every 3 minutes during an ongoing
        # incident, not the schedule interval itself.
        "schedule": crontab(minute="*/3"),
    },
    "purge-expired-verifications": {
        "task": "app.tasks.verification_purge.purge_expired_verifications",
        # Hourly: wipes stored NIN/BVN results past their retention window.
        "schedule": crontab(minute=7),
    },
    "groups-daily-run": {
        "task": "app.tasks.groups_daily.run_daily",
        # 06:00 Nigeria time (05:00 UTC) every day: new amounts due, overdue status, reminders, automatic payments, expired subscriptions.
        "schedule": crontab(hour=5, minute=0),
    },
    "expire-unclaimed-manual-jobs": {
        "task": "app.tasks.job_expiry.expire_unclaimed_jobs",
        # Every 30 minutes: fail + refund manual jobs nobody claimed within the director-set days.
        "schedule": crontab(minute="*/30"),
    },
    "convert-overdue-food-cards": {
        "task": "app.tasks.food_conversion.convert_overdue_food_cards",
        # 23:10 UTC = 00:10 in Lagos: just after the deadline day ends, and again every night (it only acts once the deadline has passed).
        "schedule": crontab(hour=23, minute=10),
    },
    "sync-vtu-plans": {
        "task": "app.tasks.vtu_sync.sync_vtu_plans",
        # 01:00 UTC = 02:00 in Lagos, every night: pulls the VTU supplier's current plans and costs (prices you set are never overwritten).
        "schedule": crontab(hour=1, minute=0),
    },
    "settle-pending-bills": {
        "task": "app.tasks.bill_resolver.sweep_pending_bills",
        # Every 2 minutes: finishes bills the app is no longer watching and picks up delayed electricity tokens.
        "schedule": crontab(minute="*/2"),
    },
    "probe-vtu-supplier": {
        "task": "app.tasks.supplier_probe.probe_vtu",
        # Every minute, read-only: a broken supplier is paused before customers can pile up behind it.
        "schedule": 60.0,
    },
    "reconcile-bills-quick": {
        "task": "app.tasks.bill_recon.reconcile_recent",
        # Every 3 hours: a failed vend that Monnify did not reverse is caught the same day, not at month end.
        "schedule": crontab(minute=10, hour="*/3"),
    },
    "reconcile-bills-daily": {
        "task": "app.tasks.bill_recon.reconcile_and_record",
        # 23:30 UTC = 00:30 in Lagos: kept in the reconciliation history.
        "schedule": crontab(hour=23, minute=30),
    },
    "auto-close-company-day": {
        "task": "app.tasks.funds_watch.auto_close_day",
        # Every 5 minutes: closes today's books once the time a director set has passed (does nothing while the switch is off).
        "schedule": crontab(minute="*/5"),
    },
    "fund-guard-scan": {
        "task": "app.tasks.fund_guard.scan",
        # Every minute: money that reached a wallet with no legitimate source (see services/fund_guard.py). Alert-only unless a director chose freeze.
        "schedule": 60.0,
    },
    "watch-monnify-settlement": {
        "task": "app.tasks.funds_watch.watch_settlement",
        # Every 30 minutes: alerts when Monnify payments are still unsettled after their expected settlement day.
        "schedule": crontab(minute="*/30"),
    },
    "prune-log-tables": {
        "task": "app.tasks.log_retention.prune_log_tables",
        # 02:30 UTC = 03:30 in Lagos, the quietest hour. Removes old rows from health_check_results and
        # analytics_events ONLY, in small batches (see app/core/log_retention.py).
        "schedule": crontab(hour=2, minute=30),
    },
    "poll-provider-tickets": {
        "task": "app.tasks.provider_poll.poll_provider_tickets",
        # Every 10 minutes; each service's own "check every N minutes" setting decides which tickets are due.
        "schedule": crontab(minute="*/10"),
    },
}

# Count ERROR log lines per minute (shared through Redis) so the monitor can alert on an error storm in the worker too.
from app.core.log_counter import install_error_counter  # noqa: E402
install_error_counter()
