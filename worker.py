"""Daily Strava synchronisation and challenge status processor.

Run daily after midnight IST. The target date is yesterday in IST.
All participants must synchronise successfully before sick-pass state is
recalculated. Activity and daily-status writes are idempotent.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from collections import defaultdict
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import requests
from supabase import Client, create_client

IST = ZoneInfo("Asia/Kolkata")
CHALLENGE_START = date(2027, 1, 3)
CHALLENGE_END = date(2027, 4, 12)
SICK_PASS_LIMIT = 3
QUALIFYING_TYPES = {"Run", "TrailRun", "VirtualRun"}
STRAVA_TOKEN_URL = "https://www.strava.com/oauth/token"
STRAVA_ACTIVITIES_URL = "https://www.strava.com/api/v3/athlete/activities"
PAGE_SIZE = 200
DB_PAGE_SIZE = 500

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("running-league-worker")


class SyncError(RuntimeError):
    """Raised when a participant cannot be synchronised completely."""


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def get_database() -> Client:
    return create_client(
        required_env("SUPABASE_URL"),
        required_env("SUPABASE_SERVICE_ROLE_KEY"),
    )


def target_challenge_date(now: datetime | None = None) -> date:
    """Return yesterday's IST date, capped to the challenge end date."""
    now = now or datetime.now(IST)
    yesterday = now.astimezone(IST).date() - timedelta(days=1)
    return min(yesterday, CHALLENGE_END)


def parse_strava_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def activity_ist_date(activity: dict[str, Any]) -> date:
    # Use UTC start_date converted to IST, not the athlete's device timezone.
    return parse_strava_datetime(activity["start_date"]).astimezone(IST).date()


def request_with_retries(
    method: str,
    url: str,
    *,
    max_attempts: int = 5,
    **kwargs: Any,
) -> requests.Response:
    last_error: Exception | None = None
    for attempt in range(max_attempts):
        try:
            response = requests.request(method, url, timeout=40, **kwargs)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == max_attempts - 1:
                    response.raise_for_status()
                retry_after = response.headers.get("Retry-After")
                delay = (
                    int(retry_after)
                    if retry_after and retry_after.isdigit()
                    else min(2 ** attempt, 30)
                )
                log.warning(
                    "Strava returned HTTP %s; retrying in %s seconds",
                    response.status_code, delay,
                )
                time.sleep(delay)
                continue
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            last_error = exc
            if attempt == max_attempts - 1:
                break
            time.sleep(min(2 ** attempt, 30))
    error_type = type(last_error).__name__ if last_error else "unknown error"
    raise SyncError(f"HTTP request failed after retries ({error_type})")


def refresh_participant_token(db: Client, participant: dict[str, Any]) -> str:
    now_epoch = int(time.time())
    expires_at = int(participant.get("token_expires_at") or 0)
    access_token = participant.get("access_token")
    refresh_token = participant.get("refresh_token")

    if not refresh_token:
        raise SyncError("Participant has no refresh token")
    if access_token and expires_at > now_epoch + 300:
        return access_token

    response = request_with_retries(
        "POST",
        STRAVA_TOKEN_URL,
        data={
            "client_id": required_env("STRAVA_CLIENT_ID"),
            "client_secret": required_env("STRAVA_CLIENT_SECRET"),
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
    )
    token_data = response.json()
    new_access = token_data.get("access_token")
    new_refresh = token_data.get("refresh_token")
    new_expiry = token_data.get("expires_at")
    if not new_access or not new_refresh or not new_expiry:
        raise SyncError("Strava token refresh response was incomplete")

    # Strava rotates refresh tokens. Persist the new pair immediately.
    db.table("participants").update({
        "access_token": new_access,
        "refresh_token": new_refresh,
        "token_expires_at": int(new_expiry),
    }).eq("id", participant["id"]).execute()

    participant["access_token"] = new_access
    participant["refresh_token"] = new_refresh
    participant["token_expires_at"] = int(new_expiry)
    return new_access


def fetch_qualifying_activities(access_token: str) -> list[dict[str, Any]]:
    start_ist = datetime.combine(CHALLENGE_START, dt_time.min, tzinfo=IST)
    after_epoch = int(start_ist.timestamp())
    headers = {"Authorization": f"Bearer {access_token}"}
    collected: list[dict[str, Any]] = []
    page = 1

    while True:
        response = request_with_retries(
            "GET",
            STRAVA_ACTIVITIES_URL,
            headers=headers,
            params={"after": after_epoch, "page": page, "per_page": PAGE_SIZE},
        )
        items = response.json()
        if not isinstance(items, list):
            raise SyncError("Strava activities response was not a list")
        if not items:
            break

        for activity in items:
            activity_type = activity.get("sport_type") or activity.get("type") or ""
            if activity_type not in QUALIFYING_TYPES:
                continue
            try:
                activity_date = activity_ist_date(activity)
            except (KeyError, TypeError, ValueError):
                log.warning("Skipping activity with invalid start date")
                continue
            if CHALLENGE_START <= activity_date <= CHALLENGE_END:
                collected.append(activity)

        if len(items) < PAGE_SIZE:
            break
        page += 1

    return collected


def upsert_activities(
    db: Client,
    participant_id: int,
    activities: list[dict[str, Any]],
) -> dict[date, float]:
    rows: list[dict[str, Any]] = []
    daily_distance: dict[date, float] = defaultdict(float)

    for activity in activities:
        activity_date = activity_ist_date(activity)
        distance_km = float(activity.get("distance") or 0) / 1000.0
        activity_id = activity.get("id")
        if not activity_id:
            continue

        daily_distance[activity_date] += distance_km
        rows.append({
            "participant_id": participant_id,
            "strava_activity_id": int(activity_id),
            "activity_name": activity.get("name"),
            "activity_date": activity_date.isoformat(),
            "distance_km": round(distance_km, 3),
            "moving_time_seconds": activity.get("moving_time"),
            "activity_type": activity.get("sport_type") or activity.get("type"),
        })

    # The database's unique strava_activity_id constraint prevents duplicates.
    for offset in range(0, len(rows), 100):
        db.table("activities").upsert(
            rows[offset:offset + 100],
            on_conflict="strava_activity_id",
        ).execute()

    return daily_distance


def load_all_participants(db: Client) -> list[dict[str, Any]]:
    participants: list[dict[str, Any]] = []
    offset = 0
    while True:
        result = (
            db.table("participants")
            .select(
                "id,strava_athlete_id,athlete_name,access_token,refresh_token,"
                "token_expires_at,sick_passes_used,disqualified"
            )
            .order("id")
            .range(offset, offset + DB_PAGE_SIZE - 1)
            .execute()
        )
        batch = result.data or []
        participants.extend(batch)
        if len(batch) < DB_PAGE_SIZE:
            break
        offset += DB_PAGE_SIZE
    return participants


def mark_sync_run(
    db: Client,
    run_date: date,
    status: str,
    *,
    started: bool = False,
    error: str | None = None,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    row: dict[str, Any] = {"run_date": run_date.isoformat(), "status": status}
    if started:
        row.update({
            "started_at": now,
            "completed_at": None,
            "error_message": None,
        })
    if status in {"completed", "failed"}:
        row["completed_at"] = now
        row["error_message"] = error
    db.table("daily_sync_runs").upsert(row, on_conflict="run_date").execute()


def process_daily_status(
    db: Client,
    participants: list[dict[str, Any]],
    daily_distances: dict[int, dict[date, float]],
    through_date: date,
) -> None:
    """Rebuild daily status chronologically after a complete global sync.

    Recalculation is idempotent and corrects a sick pass if an activity is
    synchronised late. No status is processed until every participant syncs.
    """
    challenge_days = (through_date - CHALLENGE_START).days + 1

    for participant in participants:
        participant_id = int(participant["id"])
        distance_by_day = daily_distances.get(participant_id, {})
        sick_passes_used = 0
        disqualified = False
        rows: list[dict[str, Any]] = []

        for day_offset in range(challenge_days):
            activity_date = CHALLENGE_START + timedelta(days=day_offset)
            distance = round(float(distance_by_day.get(activity_date, 0.0)), 3)
            ran = distance > 0
            sick_pass_used = False

            if not ran and not disqualified:
                if sick_passes_used < SICK_PASS_LIMIT:
                    sick_passes_used += 1
                    sick_pass_used = True
                else:
                    disqualified = True

            rows.append({
                "participant_id": participant_id,
                "activity_date": activity_date.isoformat(),
                "ran": ran,
                "distance_km": distance,
                "sick_pass_used": sick_pass_used,
                "disqualified": disqualified,
            })

        for offset in range(0, len(rows), 100):
            db.table("daily_status").upsert(
                rows[offset:offset + 100],
                on_conflict="participant_id,activity_date",
            ).execute()

        db.table("participants").update({
            "sick_passes_used": sick_passes_used,
            "disqualified": disqualified,
        }).eq("id", participant_id).execute()

        log.info(
            "Processed participant_id=%s; days=%s; sick_passes=%s; disqualified=%s",
            participant_id, challenge_days, sick_passes_used, disqualified,
        )


def main() -> int:
    db = get_database()
    run_date = target_challenge_date()

    if run_date < CHALLENGE_START:
        log.info("Challenge has not started; target date is %s", run_date)
        return 0

    mark_sync_run(db, run_date, "running", started=True)
    participants = load_all_participants(db)
    if not participants:
        log.warning("No participants registered; marking sync complete")
        mark_sync_run(db, run_date, "completed")
        return 0

    all_daily_distances: dict[int, dict[date, float]] = {}
    failures: list[str] = []

    for participant in participants:
        participant_id = int(participant["id"])
        athlete_name = participant.get("athlete_name") or f"participant {participant_id}"
        try:
            access_token = refresh_participant_token(db, participant)
            activities = fetch_qualifying_activities(access_token)
            all_daily_distances[participant_id] = upsert_activities(
                db, participant_id, activities
            )
            log.info(
                "Synchronised participant_id=%s: %s qualifying activities",
                participant_id, len(activities),
            )
        except Exception as exc:
            # Fail closed: a partial global sync must never consume sick passes.
            failures.append(
                f"participant_id={participant_id} ({athlete_name}): {type(exc).__name__}"
            )
            log.error(
                "Synchronisation failed for participant_id=%s (%s)",
                participant_id, type(exc).__name__,
            )

    if failures:
        summary = "; ".join(failures)[:1800]
        mark_sync_run(db, run_date, "failed", error=summary)
        log.error(
            "Global sync incomplete. Sick passes were NOT processed. %s",
            summary,
        )
        return 1

    # This block is reached only after every participant sync and activity
    # upsert has succeeded.
    process_daily_status(db, participants, all_daily_distances, run_date)
    mark_sync_run(db, run_date, "completed")
    log.info("League processing completed successfully for %s", run_date)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        log.exception("Worker terminated before completion (%s)", type(exc).__name__)
        sys.exit(1)
