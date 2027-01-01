from __future__ import annotations

import sqlite3
import threading
import secrets
import time
import json
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from .ai_booklets import AI_BOOKLET_PRICE_RIALS, ai_booklet_offer_ref
from .cart import CHECKOUT_MAX_ITEMS, CART_MAX_ITEMS, cart_item_key, normalize_cart_item, normalize_discount_code
from .payments import effective_status, iso_utc, normalize_audience, normalize_student_number, product_eligibility
from .subscriptions import (
    DEFAULT_ACTIVE_FROM_JALALI,
    DEFAULT_MONTHLY_PRICE_RIALS,
    DEFAULT_TERM,
    SUBSCRIPTION_OFFER_REF_PREFIX,
    SubscriptionIdentity,
    billing_period_for,
    billing_period_from_key,
    gregorian_to_jalali,
    jalali_midnight_utc,
    parse_jalali_date,
    policy_is_effective,
    subscription_identity_from_directory,
    tehran_timezone,
    utc_iso,
)


PAYMENT_OFFERS_SCHEMA = """
CREATE TABLE IF NOT EXISTS payment_offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL UNIQUE,
    share_token TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    amount_rials INTEGER NOT NULL CHECK(amount_rials >= 10000),
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('draft','scheduled','active','paused','expired','archived')),
    audience_json TEXT NOT NULL DEFAULT '{"mode":"all","cohorts":[],"studentNumbers":[],"listRefs":[]}',
    available_from TEXT NOT NULL DEFAULT '',
    expires_at TEXT NOT NULL DEFAULT '',
    capacity INTEGER NOT NULL DEFAULT 0 CHECK(capacity >= 0),
    max_per_user INTEGER NOT NULL DEFAULT 1 CHECK(max_per_user >= 0),
    allow_multiple INTEGER NOT NULL DEFAULT 0 CHECK(allow_multiple IN (0,1)),
    fulfillment_json TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_payment_offers_status_updated
    ON payment_offers(status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_payment_offers_window
    ON payment_offers(status, available_from, expires_at);
CREATE TABLE IF NOT EXISTS paid_file_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL UNIQUE,
    source_platform TEXT NOT NULL DEFAULT 'telegram' CHECK(source_platform = 'telegram'),
    source_chat_id INTEGER NOT NULL,
    source_message_id INTEGER NOT NULL,
    telegram_method TEXT NOT NULL CHECK(telegram_method IN (
        'sendDocument','sendAudio','sendVoice','sendVideo','sendAnimation','sendPhoto','sendVideoNote','sendSticker'
    )),
    file_id TEXT NOT NULL,
    file_unique_id TEXT NOT NULL DEFAULT '',
    file_name TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0 CHECK(file_size >= 0),
    caption TEXT NOT NULL DEFAULT '',
    media_label TEXT NOT NULL DEFAULT 'فایل',
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_paid_file_assets_active
    ON paid_file_assets(active, updated_at DESC);
CREATE TABLE IF NOT EXISTS payment_audiences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    members_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payment_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_user_id INTEGER NOT NULL,
    actor_platform TEXT NOT NULL,
    action TEXT NOT NULL,
    offer_ref TEXT NOT NULL DEFAULT '',
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_payment_audit_offer_created
    ON payment_audit(offer_ref, created_at DESC);
CREATE TABLE IF NOT EXISTS payment_reminder_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL UNIQUE,
    offer_ref TEXT NOT NULL,
    platform TEXT NOT NULL,
    recipient_hash TEXT NOT NULL,
    recipient_count INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('preview','sending','sent','failed','canceled')),
    sent_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS commerce_carts (
    subject_key TEXT PRIMARY KEY,
    student_number TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    items_json TEXT NOT NULL DEFAULT '[]',
    discount_code TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS commerce_discount_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK(kind IN ('percent','fixed')),
    amount INTEGER NOT NULL CHECK(amount > 0),
    min_subtotal_rials INTEGER NOT NULL DEFAULT 0 CHECK(min_subtotal_rials >= 0),
    max_uses INTEGER NOT NULL DEFAULT 0 CHECK(max_uses >= 0),
    expires_at TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_by INTEGER NOT NULL DEFAULT 0,
    created_by_platform TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_commerce_discount_codes_active
    ON commerce_discount_codes(active, updated_at DESC);
CREATE TABLE IF NOT EXISTS commerce_cart_checkouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    order_token TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL,
    platform_user_id INTEGER NOT NULL,
    subject_key TEXT NOT NULL,
    student_number TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    items_json TEXT NOT NULL,
    subtotal_rials INTEGER NOT NULL CHECK(subtotal_rials >= 0),
    discount_code TEXT NOT NULL DEFAULT '',
    discount_amount_rials INTEGER NOT NULL DEFAULT 0 CHECK(discount_amount_rials >= 0),
    amount_rials INTEGER NOT NULL CHECK(amount_rials >= 0),
    status TEXT NOT NULL DEFAULT 'bound' CHECK(status IN ('bound','activated','failed')),
    verified_delivery_id TEXT NOT NULL DEFAULT '',
    verified_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_commerce_cart_checkouts_subject
    ON commerce_cart_checkouts(subject_key, created_at DESC);
CREATE TABLE IF NOT EXISTS commerce_cart_fulfillments (
    order_token TEXT NOT NULL,
    item_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('activated','queued','complete')),
    detail_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(order_token, item_key)
);
CREATE TABLE IF NOT EXISTS term_access_policies (
    term INTEGER PRIMARY KEY CHECK(term BETWEEN 1 AND 12),
    mode TEXT NOT NULL DEFAULT 'open' CHECK(mode IN ('open','subscription')),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    monthly_price_rials INTEGER NOT NULL CHECK(monthly_price_rials >= 10000),
    active_from_jalali TEXT NOT NULL,
    renewal_reminders_enabled INTEGER NOT NULL DEFAULT 1 CHECK(renewal_reminders_enabled IN (0,1)),
    offer_ref TEXT NOT NULL UNIQUE,
    version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS term_access_entitlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_key TEXT NOT NULL,
    student_number TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    term INTEGER NOT NULL CHECK(term BETWEEN 1 AND 12),
    access_type TEXT NOT NULL CHECK(access_type IN ('paid_subscription','complimentary')),
    billing_period TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','expired','revoked')),
    granted_at TEXT NOT NULL,
    expires_at TEXT NOT NULL DEFAULT '',
    granted_by INTEGER NOT NULL DEFAULT 0,
    granted_by_platform TEXT NOT NULL DEFAULT 'system',
    payment_order_token TEXT NOT NULL DEFAULT '',
    payment_order_ref TEXT NOT NULL DEFAULT '',
    revoked_at TEXT NOT NULL DEFAULT '',
    revoked_by INTEGER NOT NULL DEFAULT 0,
    revoked_by_platform TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subject_key, term, access_type, billing_period)
);
CREATE INDEX IF NOT EXISTS idx_term_entitlement_access
    ON term_access_entitlements(subject_key, term, status, access_type, billing_period);
CREATE INDEX IF NOT EXISTS idx_term_entitlement_period
    ON term_access_entitlements(term, billing_period, access_type, status);
CREATE TABLE IF NOT EXISTS term_subscription_checkouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL,
    platform_user_id INTEGER NOT NULL,
    subject_key TEXT NOT NULL,
    student_number TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    term INTEGER NOT NULL CHECK(term BETWEEN 1 AND 12),
    billing_period TEXT NOT NULL,
    amount_rials INTEGER NOT NULL CHECK(amount_rials >= 10000),
    offer_ref TEXT NOT NULL,
    offer_version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'created' CHECK(status IN ('created','bound','activated','failed')),
    order_token TEXT NOT NULL DEFAULT '',
    verified_delivery_id TEXT NOT NULL DEFAULT '',
    verified_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(platform, platform_user_id, term, billing_period),
    UNIQUE(order_token),
    UNIQUE(verified_delivery_id)
);
CREATE INDEX IF NOT EXISTS idx_term_checkout_subject
    ON term_subscription_checkouts(subject_key, term, billing_period, status);
CREATE TABLE IF NOT EXISTS ai_booklet_checkouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL,
    platform_user_id INTEGER NOT NULL,
    subject_key TEXT NOT NULL,
    student_number TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    term INTEGER NOT NULL CHECK(term BETWEEN 1 AND 12),
    course_code TEXT NOT NULL,
    course_tag TEXT NOT NULL DEFAULT '',
    session_no INTEGER NOT NULL CHECK(session_no BETWEEN 1 AND 40),
    amount_rials INTEGER NOT NULL CHECK(amount_rials >= 10000),
    offer_ref TEXT NOT NULL,
    offer_version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'created' CHECK(status IN ('created','bound','activated','failed')),
    order_token TEXT NOT NULL DEFAULT '',
    verified_delivery_id TEXT NOT NULL DEFAULT '',
    verified_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(platform, platform_user_id, term, course_code, session_no)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_booklet_checkout_order
    ON ai_booklet_checkouts(order_token) WHERE order_token!='';
CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_booklet_checkout_delivery
    ON ai_booklet_checkouts(verified_delivery_id) WHERE verified_delivery_id!='';
CREATE INDEX IF NOT EXISTS idx_ai_booklet_checkout_subject
    ON ai_booklet_checkouts(subject_key, term, course_code, session_no, status);
CREATE TABLE IF NOT EXISTS ai_booklet_entitlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_key TEXT NOT NULL,
    student_number TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    term INTEGER NOT NULL CHECK(term BETWEEN 1 AND 12),
    course_code TEXT NOT NULL,
    course_tag TEXT NOT NULL DEFAULT '',
    session_no INTEGER NOT NULL CHECK(session_no BETWEEN 1 AND 40),
    amount_rials INTEGER NOT NULL CHECK(amount_rials >= 10000),
    paid_amount_rials INTEGER NOT NULL DEFAULT -1 CHECK(paid_amount_rials >= -1),
    granted_at TEXT NOT NULL,
    payment_order_token TEXT NOT NULL UNIQUE,
    payment_order_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subject_key, term, course_code, session_no)
);
CREATE INDEX IF NOT EXISTS idx_ai_booklet_entitlement_access
    ON ai_booklet_entitlements(subject_key, term, course_code, session_no);
CREATE TABLE IF NOT EXISTS term_access_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    term INTEGER NOT NULL DEFAULT 0,
    subject_key TEXT NOT NULL DEFAULT '',
    entitlement_id INTEGER NOT NULL DEFAULT 0,
    actor_user_id INTEGER NOT NULL DEFAULT 0,
    actor_platform TEXT NOT NULL DEFAULT 'system',
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_term_access_audit_created
    ON term_access_audit(term, created_at DESC);
CREATE TABLE IF NOT EXISTS term_subscription_renewal_notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term INTEGER NOT NULL CHECK(term BETWEEN 1 AND 12),
    billing_period TEXT NOT NULL,
    platform TEXT NOT NULL,
    platform_user_id INTEGER NOT NULL,
    subject_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'sending' CHECK(status IN ('sending','sent','failed')),
    attempts INTEGER NOT NULL DEFAULT 1,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(term, billing_period, platform, platform_user_id)
);
CREATE TABLE IF NOT EXISTS daily_content_digests (
    digest_date TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    source_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS daily_content_digest_deliveries (
    digest_date TEXT NOT NULL,
    platform TEXT NOT NULL,
    platform_user_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sent','failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    sent_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(digest_date, platform, platform_user_id)
);
CREATE INDEX IF NOT EXISTS idx_daily_content_digest_delivery_status
    ON daily_content_digest_deliveries(digest_date, platform, status);
"""

# A file that failed this many times is given up on (see failed_protected_media_candidates).
MAX_DELIVERY_ATTEMPTS = 12

PAYMENT_OFFER_COLUMNS = (
    "id,ref,share_token,title,description,amount_rials,status,audience_json,available_from,"
    "expires_at,capacity,max_per_user,fulfillment_json,version,created_at,updated_at,allow_multiple"
)


def _migrate_offer_quantity_schema(connection: sqlite3.Connection) -> None:
    # Telegram and Bale share the offer store; inspect the columns only after
    # obtaining the SQLite writer lock so their simultaneous startups serialize.
    connection.execute("BEGIN IMMEDIATE")
    try:
        columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(payment_offers)")}
        if "allow_multiple" not in columns:
            connection.execute(
                "ALTER TABLE payment_offers ADD COLUMN allow_multiple INTEGER NOT NULL DEFAULT 0 "
                "CHECK(allow_multiple IN (0,1))"
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def _migrate_payment_schema(connection: sqlite3.Connection) -> None:
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(payment_offers)")}
    if not columns:
        connection.executescript(PAYMENT_OFFERS_SCHEMA)
        _migrate_offer_quantity_schema(connection)
        connection.commit()
        return
    if "share_token" in columns and "audience_json" in columns and "version" in columns:
        connection.executescript(PAYMENT_OFFERS_SCHEMA)
        _migrate_offer_quantity_schema(connection)
        connection.commit()
        return
    connection.execute("BEGIN IMMEDIATE")
    try:
        columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(payment_offers)")}
        if "share_token" in columns and "audience_json" in columns and "version" in columns:
            connection.commit()
            connection.executescript(PAYMENT_OFFERS_SCHEMA)
            _migrate_offer_quantity_schema(connection)
            connection.commit()
            return
        rows = connection.execute(
            "SELECT id,ref,title,description,amount_rials,status,created_at,updated_at FROM payment_offers"
        ).fetchall()
        connection.execute("DROP INDEX IF EXISTS idx_payment_offers_status_updated")
        connection.execute("ALTER TABLE payment_offers RENAME TO payment_offers_legacy")
        connection.execute(
            "CREATE TABLE payment_offers ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,ref TEXT NOT NULL UNIQUE,share_token TEXT NOT NULL UNIQUE,"
            "title TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',amount_rials INTEGER NOT NULL CHECK(amount_rials>=10000),"
            "status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('draft','scheduled','active','paused','expired','archived')),"
            "audience_json TEXT NOT NULL,available_from TEXT NOT NULL DEFAULT '',expires_at TEXT NOT NULL DEFAULT '',"
            "capacity INTEGER NOT NULL DEFAULT 0 CHECK(capacity>=0),max_per_user INTEGER NOT NULL DEFAULT 1 CHECK(max_per_user>=0),"
            "fulfillment_json TEXT NOT NULL DEFAULT '{}',version INTEGER NOT NULL DEFAULT 1 CHECK(version>=1),"
            "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        for row in rows:
            legacy_status = str(row[5])
            status = {"active": "active", "inactive": "paused", "deleted": "archived"}.get(legacy_status, "draft")
            connection.execute(
                "INSERT INTO payment_offers(id,ref,share_token,title,description,amount_rials,status,audience_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (int(row[0]), str(row[1]), secrets.token_urlsafe(16), str(row[2]), str(row[3]), int(row[4]), status,
                 json.dumps(normalize_audience({"mode": "all"}), separators=(",", ":")), str(row[6]), str(row[7])),
            )
        connection.execute("DROP TABLE payment_offers_legacy")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    connection.executescript(PAYMENT_OFFERS_SCHEMA)
    _migrate_offer_quantity_schema(connection)
    connection.commit()


def _migrate_ai_booklet_pricing_schema(connection: sqlite3.Connection) -> None:
    columns = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(ai_booklet_entitlements)")
    }
    if not columns or "paid_amount_rials" in columns:
        return
    connection.execute(
        "ALTER TABLE ai_booklet_entitlements "
        "ADD COLUMN paid_amount_rials INTEGER NOT NULL DEFAULT -1 "
        "CHECK(paid_amount_rials >= -1)"
    )
    connection.commit()


def _migrate_protected_media_schema(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='protected_media_sources'"
    ).fetchone()
    current_sql = str(row[0] or "") if row else ""
    target_unique = "UNIQUE(source_chat_id, source_message_id, content_kind, course_code, session_no)"
    if row is None or ("ai_booklet" in current_sql and "dentnote" in current_sql and "flashcard" in current_sql and "fast_review" in current_sql and target_unique in current_sql):
        return
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute("DROP INDEX IF EXISTS idx_protected_media_lookup")
        connection.execute(
            "ALTER TABLE protected_media_sources RENAME TO protected_media_sources_legacy_routes"
        )
        connection.execute(
            "CREATE TABLE protected_media_sources ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "source_chat_id INTEGER NOT NULL,"
            "source_message_id INTEGER NOT NULL,"
            "course_code TEXT NOT NULL,"
            "course_name TEXT NOT NULL,"
            "course_tag TEXT NOT NULL,"
            "term INTEGER NOT NULL CHECK(term BETWEEN 1 AND 12),"
            "session_no INTEGER NOT NULL CHECK(session_no BETWEEN 1 AND 40),"
            "content_kind TEXT NOT NULL CHECK(content_kind IN "
            "('voice','power','booklet','reference','ai_booklet','dentnote','flashcard','fast_review')),"
            "telegram_method TEXT NOT NULL CHECK(telegram_method IN "
            "('sendDocument','sendAudio','sendVoice')),"
            "file_id TEXT NOT NULL DEFAULT '',"
            "file_unique_id TEXT NOT NULL DEFAULT '',"
            "file_name TEXT NOT NULL DEFAULT '',"
            "mime_type TEXT NOT NULL DEFAULT '',"
            "caption TEXT NOT NULL DEFAULT '',"
            "active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),"
            "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,"
            "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,"
            "UNIQUE(source_chat_id, source_message_id, content_kind, course_code, session_no))"
        )
        connection.execute(
            "INSERT INTO protected_media_sources("
            "id,source_chat_id,source_message_id,course_code,course_name,course_tag,term,session_no,"
            "content_kind,telegram_method,file_id,file_unique_id,file_name,mime_type,caption,active,"
            "created_at,updated_at) "
            "SELECT id,source_chat_id,source_message_id,course_code,course_name,course_tag,term,session_no,"
            "content_kind,telegram_method,file_id,file_unique_id,file_name,mime_type,caption,active,"
            "created_at,updated_at FROM protected_media_sources_legacy_routes"
        )
        connection.execute("DROP TABLE protected_media_sources_legacy_routes")
        connection.execute(
            "CREATE INDEX idx_protected_media_lookup "
            "ON protected_media_sources(course_code, term, session_no, content_kind, active)"
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def _migrate_delivery_schema(connection: sqlite3.Connection) -> None:
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(protected_media_deliveries)")}
    if "source_type" not in columns:
        connection.execute(
            "ALTER TABLE protected_media_deliveries ADD COLUMN source_type TEXT NOT NULL DEFAULT 'booklet'"
        )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_protected_media_deliveries_target "
        "ON protected_media_deliveries(user_id, source_id, source_type, id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_protected_media_tag "
        "ON protected_media_sources(course_tag, term, content_kind, session_no, active)"
    )
    connection.commit()


class BotState:
    def __init__(self, path: Path, *, payment_offers_path: Path | None = None) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.connection = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA busy_timeout=10000")
        # Private per-platform state only. The shared payment database keeps the
        # default (FULL) durability.
        if payment_offers_path is not None and payment_offers_path != path:
            self.connection.execute("PRAGMA synchronous=NORMAL")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS runtime_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bot_users (
                telegram_user_id INTEGER PRIMARY KEY,
                first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_section TEXT NOT NULL DEFAULT 'home'
            );
            CREATE TABLE IF NOT EXISTS notification_refs (
                ref TEXT PRIMARY KEY,
                notification_id TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS notification_delivery_receipts (
                delivery_id TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS navid_captcha_challenge (
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                daily_date TEXT NOT NULL,
                message_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS hamiad_captcha_challenge (
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                challenge_ref TEXT NOT NULL,
                message_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS integration_captcha_challenges (
                user_id INTEGER PRIMARY KEY,
                challenge_ref TEXT NOT NULL,
                job_ref TEXT NOT NULL,
                connector TEXT NOT NULL,
                message_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS payment_links (
                order_token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bot_dialogs (
                user_id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                step TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS reply_keyboard_state (
                user_id INTEGER PRIMARY KEY,
                active INTEGER NOT NULL DEFAULT 0 CHECK(active IN (0,1)),
                cleanup_version TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS bot_ui_preferences (
                user_id INTEGER PRIMARY KEY,
                button_mode TEXT NOT NULL DEFAULT 'inline' CHECK(button_mode IN ('inline','reply')),
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS bot_reply_navigation (
                user_id INTEGER PRIMARY KEY,
                choices_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS protected_media_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_chat_id INTEGER NOT NULL,
                source_message_id INTEGER NOT NULL,
                course_code TEXT NOT NULL,
                course_name TEXT NOT NULL,
                course_tag TEXT NOT NULL,
                term INTEGER NOT NULL CHECK(term BETWEEN 1 AND 12),
                session_no INTEGER NOT NULL CHECK(session_no BETWEEN 1 AND 40),
                content_kind TEXT NOT NULL CHECK(content_kind IN ('voice','power','booklet','reference','ai_booklet','dentnote','flashcard','fast_review')),
                telegram_method TEXT NOT NULL CHECK(telegram_method IN ('sendDocument','sendAudio','sendVoice')),
                file_id TEXT NOT NULL DEFAULT '',
                file_unique_id TEXT NOT NULL DEFAULT '',
                file_name TEXT NOT NULL DEFAULT '',
                mime_type TEXT NOT NULL DEFAULT '',
                caption TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(source_chat_id, source_message_id, content_kind, course_code, session_no)
            );
            CREATE INDEX IF NOT EXISTS idx_protected_media_lookup
                ON protected_media_sources(course_code, term, session_no, content_kind, active);
            CREATE TABLE IF NOT EXISTS personalized_media_cache (
                user_id INTEGER NOT NULL,
                source_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                file_unique_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(user_id, source_id)
            );
            CREATE TABLE IF NOT EXISTS booklet_issuances (
                issuance_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                source_id INTEGER NOT NULL,
                document_id TEXT NOT NULL,
                trace_code TEXT NOT NULL UNIQUE,
                fingerprint_hash TEXT NOT NULL,
                watermark_version TEXT NOT NULL,
                source_hash TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('queued','processing','sent','failed')),
                issued_at TEXT NOT NULL DEFAULT '',
                telegram_file_id TEXT NOT NULL DEFAULT '',
                telegram_file_unique_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, document_id, source_hash, watermark_version)
            );
            CREATE INDEX IF NOT EXISTS idx_booklet_issuance_lookup
                ON booklet_issuances(user_id, source_id, document_id, watermark_version, status);
            CREATE INDEX IF NOT EXISTS idx_booklet_issuance_forensic
                ON booklet_issuances(document_id, source_hash, watermark_version);
            CREATE TABLE IF NOT EXISTS booklet_request_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                document_id TEXT NOT NULL,
                requested_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_booklet_request_rate
                ON booklet_request_events(user_id, requested_at);
            CREATE INDEX IF NOT EXISTS idx_booklet_request_document
                ON booklet_request_events(user_id, document_id, requested_at);
            CREATE TABLE IF NOT EXISTS protected_media_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                source_id INTEGER NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('sent','failed','denied')),
                message_id INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                source_type TEXT NOT NULL DEFAULT 'booklet'
            );
            """
        )
        self.connection.commit()
        _migrate_protected_media_schema(self.connection)
        _migrate_delivery_schema(self.connection)
        _migrate_payment_schema(self.connection)
        _migrate_ai_booklet_pricing_schema(self.connection)
        self._payment_connection_owned = payment_offers_path is not None and payment_offers_path != path
        if self._payment_connection_owned:
            assert payment_offers_path is not None
            payment_offers_path.parent.mkdir(parents=True, exist_ok=True)
            self.payment_connection = sqlite3.connect(payment_offers_path, timeout=10, check_same_thread=False)
            self.payment_connection.execute("PRAGMA journal_mode=WAL")
            self.payment_connection.execute("PRAGMA busy_timeout=10000")
            _migrate_payment_schema(self.payment_connection)
            _migrate_ai_booklet_pricing_schema(self.payment_connection)
        else:
            self.payment_connection = self.connection
        self._ensure_default_term_access_policy()
        self._separate_legacy_paid_file_deliveries()

    def _separate_legacy_paid_file_deliveries(self) -> None:
        """Old failed rows never said which table source_id came from.

        Paid files and booklets have independent ids, so an ambiguous old
        failure must not be replayed as a (possibly different) booklet.
        """
        marker = "delivery_source_type_migrated"
        with self._lock:
            if self.runtime_value(marker):
                return
            asset_ids = [
                int(row[0]) for row in self.payment_connection.execute("SELECT id FROM paid_file_assets").fetchall()
            ]
            self.connection.executemany(
                "UPDATE protected_media_deliveries SET source_type='unknown' "
                "WHERE source_id=? AND source_type='booklet' AND status='failed'",
                [(asset_id,) for asset_id in asset_ids],
            )
            self.connection.commit()
            self.set_runtime_value(marker, "1")

    @staticmethod
    def _offer_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        try:
            audience = normalize_audience(json.loads(str(row[7]) or "{}"))
        except (ValueError, TypeError, json.JSONDecodeError):
            audience = normalize_audience({"mode": "all"})
        try:
            fulfillment = json.loads(str(row[12]) or "{}")
        except json.JSONDecodeError:
            fulfillment = {}
        if not isinstance(fulfillment, dict):
            fulfillment = {}
        value = {
            "id": int(row[0]),
            "ref": str(row[1]),
            "shareToken": str(row[2]),
            "title": str(row[3]),
            "description": str(row[4]),
            "amountRials": int(row[5]),
            "status": str(row[6]),
            "audience": audience,
            "availableFrom": str(row[8]),
            "expiresAt": str(row[9]),
            "capacity": int(row[10]),
            "maxPurchasesPerUser": int(row[11]),
            "fulfillment": fulfillment,
            "version": int(row[13]),
            "createdAt": str(row[14]),
            "updatedAt": str(row[15]),
            "allowMultiple": bool(row[16]),
        }
        value["effectiveStatus"] = effective_status(value)
        return value

    def _payment_audit(
        self,
        action: str,
        *,
        actor_user_id: int,
        actor_platform: str,
        offer_ref: str = "",
        before: dict | None = None,
        after: dict | None = None,
        note: str = "",
    ) -> None:
        self.payment_connection.execute(
            "INSERT INTO payment_audit(actor_user_id,actor_platform,action,offer_ref,before_json,after_json,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                int(actor_user_id), str(actor_platform)[:16], str(action)[:64], str(offer_ref)[:80],
                json.dumps(before or {}, ensure_ascii=False, separators=(",", ":")),
                json.dumps(after or {}, ensure_ascii=False, separators=(",", ":")),
                " ".join(str(note).split())[:240],
            ),
        )

    @staticmethod
    def _term_policy_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        return {
            "term": int(row[0]),
            "mode": str(row[1]),
            "enabled": bool(row[2]),
            "monthlyPriceRials": int(row[3]),
            "activeFromJalali": str(row[4]),
            "renewalRemindersEnabled": bool(row[5]),
            "offerRef": str(row[6]),
            "version": int(row[7]),
            "createdAt": str(row[8]),
            "updatedAt": str(row[9]),
        }

    @staticmethod
    def _term_entitlement_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        return {
            "id": int(row[0]), "subjectKey": str(row[1]), "studentNumber": str(row[2]),
            "displayName": str(row[3]), "term": int(row[4]), "accessType": str(row[5]),
            "billingPeriod": str(row[6]), "status": str(row[7]), "grantedAt": str(row[8]),
            "expiresAt": str(row[9]), "grantedBy": int(row[10]), "grantedByPlatform": str(row[11]),
            "paymentOrderToken": str(row[12]), "paymentOrderRef": str(row[13]),
            "revokedAt": str(row[14]), "revokedBy": int(row[15]),
            "revokedByPlatform": str(row[16]), "note": str(row[17]),
            "createdAt": str(row[18]), "updatedAt": str(row[19]),
        }

    @staticmethod
    def _term_checkout_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        return {
            "id": int(row[0]), "requestId": str(row[1]), "platform": str(row[2]),
            "platformUserId": int(row[3]), "subjectKey": str(row[4]), "studentNumber": str(row[5]),
            "displayName": str(row[6]), "term": int(row[7]), "billingPeriod": str(row[8]),
            "amountRials": int(row[9]), "offerRef": str(row[10]), "offerVersion": int(row[11]),
            "status": str(row[12]), "orderToken": str(row[13]),
            "verifiedDeliveryId": str(row[14]), "verifiedAt": str(row[15]),
            "createdAt": str(row[16]), "updatedAt": str(row[17]),
        }

    @staticmethod
    def _ai_booklet_checkout_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        return {
            "id": int(row[0]), "requestId": str(row[1]), "platform": str(row[2]),
            "platformUserId": int(row[3]), "subjectKey": str(row[4]), "studentNumber": str(row[5]),
            "displayName": str(row[6]), "term": int(row[7]), "courseCode": str(row[8]),
            "courseTag": str(row[9]), "sessionNo": int(row[10]), "amountRials": int(row[11]),
            "offerRef": str(row[12]), "offerVersion": int(row[13]), "status": str(row[14]),
            "orderToken": str(row[15]), "verifiedDeliveryId": str(row[16]),
            "verifiedAt": str(row[17]), "createdAt": str(row[18]), "updatedAt": str(row[19]),
        }

    @staticmethod
    def _ai_booklet_entitlement_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        return {
            "id": int(row[0]), "subjectKey": str(row[1]), "studentNumber": str(row[2]),
            "displayName": str(row[3]), "term": int(row[4]), "courseCode": str(row[5]),
            "courseTag": str(row[6]), "sessionNo": int(row[7]), "amountRials": int(row[8]),
            "grantedAt": str(row[9]), "paymentOrderToken": str(row[10]),
            "paymentOrderRef": str(row[11]), "createdAt": str(row[12]), "updatedAt": str(row[13]),
        }

    def _term_access_audit(
        self,
        action: str,
        *,
        term: int = 0,
        subject_key: str = "",
        entitlement_id: int = 0,
        actor_user_id: int = 0,
        actor_platform: str = "system",
        before: dict | None = None,
        after: dict | None = None,
        note: str = "",
    ) -> None:
        self.payment_connection.execute(
            "INSERT INTO term_access_audit(action,term,subject_key,entitlement_id,actor_user_id,actor_platform,"
            "before_json,after_json,note) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                str(action)[:64], max(0, int(term)), str(subject_key)[:96], max(0, int(entitlement_id)),
                max(0, int(actor_user_id)), str(actor_platform)[:16],
                json.dumps(before or {}, ensure_ascii=False, separators=(",", ":")),
                json.dumps(after or {}, ensure_ascii=False, separators=(",", ":")),
                " ".join(str(note).split())[:240],
            ),
        )

    def _ensure_default_term_access_policy(self) -> None:
        offer_ref = f"{SUBSCRIPTION_OFFER_REF_PREFIX}{DEFAULT_TERM}"
        start_year, start_month, start_day = parse_jalali_date(DEFAULT_ACTIVE_FROM_JALALI)
        available_from = utc_iso(jalali_midnight_utc(start_year, start_month, start_day))
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                inserted = self.payment_connection.execute(
                    "INSERT OR IGNORE INTO term_access_policies(term,mode,enabled,monthly_price_rials,"
                    "active_from_jalali,renewal_reminders_enabled,offer_ref) VALUES(?,?,?,?,?,?,?)",
                    (
                        DEFAULT_TERM, "subscription", 1, DEFAULT_MONTHLY_PRICE_RIALS,
                        DEFAULT_ACTIVE_FROM_JALALI, 1, offer_ref,
                    ),
                ).rowcount
                self.payment_connection.execute(
                    "INSERT OR IGNORE INTO payment_offers(ref,share_token,title,description,amount_rials,status,"
                    "audience_json,available_from,expires_at,capacity,max_per_user,fulfillment_json) "
                    "VALUES(?,?,?,?,?,'scheduled',?,?, '',0,0,?)",
                    (
                        offer_ref, secrets.token_urlsafe(16), "اشتراک جزوات ترم هفتم",
                        "دسترسی ماهانه بر پایهٔ ماه شمسی؛ خرید وسط ماه تا پایان همان ماه معتبر است.",
                        DEFAULT_MONTHLY_PRICE_RIALS,
                        json.dumps(normalize_audience({"mode": "all"}), separators=(",", ":")),
                        available_from,
                        json.dumps({"kind": "term_subscription", "term": DEFAULT_TERM}, separators=(",", ":")),
                    ),
                )
                if inserted:
                    self._term_access_audit(
                        "policy-created", term=DEFAULT_TERM,
                        after={"mode": "subscription", "enabled": True, "priceRials": DEFAULT_MONTHLY_PRICE_RIALS,
                               "activeFromJalali": DEFAULT_ACTIVE_FROM_JALALI},
                    )
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise

    def term_access_policy(self, term: int) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT term,mode,enabled,monthly_price_rials,active_from_jalali,renewal_reminders_enabled,"
                "offer_ref,version,created_at,updated_at FROM term_access_policies WHERE term=?",
                (int(term),),
            ).fetchone()
        return self._term_policy_payload(row)

    def term_access_policies(self) -> list[dict]:
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT term,mode,enabled,monthly_price_rials,active_from_jalali,renewal_reminders_enabled,"
                "offer_ref,version,created_at,updated_at FROM term_access_policies ORDER BY term"
            ).fetchall()
        return [dict(value) for row in rows if (value := self._term_policy_payload(row)) is not None]

    def update_term_access_policy(
        self,
        term: int,
        changes: dict,
        *,
        actor_user_id: int,
        actor_platform: str,
        note: str = "",
    ) -> dict:
        term = int(term)
        if not 1 <= term <= 12:
            raise ValueError("Invalid term")
        current = self.term_access_policy(term)
        if current is None:
            offer_ref = f"{SUBSCRIPTION_OFFER_REF_PREFIX}{term}"
            with self._lock:
                self.payment_connection.execute(
                    "INSERT INTO term_access_policies(term,mode,enabled,monthly_price_rials,active_from_jalali,"
                    "renewal_reminders_enabled,offer_ref) VALUES(?,?,?,?,?,?,?)",
                    (term, "open", 0, DEFAULT_MONTHLY_PRICE_RIALS, DEFAULT_ACTIVE_FROM_JALALI, 1, offer_ref),
                )
                self.payment_connection.commit()
            current = self.term_access_policy(term)
        assert current is not None
        updated = dict(current)
        if "mode" in changes:
            mode = str(changes["mode"])
            if mode not in {"open", "subscription"}:
                raise ValueError("Invalid access mode")
            updated["mode"] = mode
        if "enabled" in changes:
            updated["enabled"] = bool(changes["enabled"])
        if "monthlyPriceRials" in changes:
            amount = int(changes["monthlyPriceRials"])
            if not 10000 <= amount <= 100_000_000_000:
                raise ValueError("Invalid subscription amount")
            updated["monthlyPriceRials"] = amount
        if "activeFromJalali" in changes:
            value = str(changes["activeFromJalali"])
            parse_jalali_date(value)
            updated["activeFromJalali"] = value
        if "renewalRemindersEnabled" in changes:
            updated["renewalRemindersEnabled"] = bool(changes["renewalRemindersEnabled"])
        year, month, day = parse_jalali_date(updated["activeFromJalali"])
        available_from = utc_iso(jalali_midnight_utc(year, month, day))
        offer_ref = str(updated["offerRef"])
        offer_status = "scheduled" if updated["enabled"] and updated["mode"] == "subscription" else "paused"
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                self.payment_connection.execute(
                    "UPDATE term_access_policies SET mode=?,enabled=?,monthly_price_rials=?,active_from_jalali=?,"
                    "renewal_reminders_enabled=?,version=version+1,updated_at=CURRENT_TIMESTAMP WHERE term=?",
                    (
                        updated["mode"], int(updated["enabled"]), int(updated["monthlyPriceRials"]),
                        updated["activeFromJalali"], int(updated["renewalRemindersEnabled"]), term,
                    ),
                )
                self.payment_connection.execute(
                    "INSERT INTO payment_offers(ref,share_token,title,description,amount_rials,status,audience_json,"
                    "available_from,expires_at,capacity,max_per_user,fulfillment_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(ref) DO UPDATE SET amount_rials=excluded.amount_rials,status=excluded.status,"
                    "available_from=excluded.available_from,fulfillment_json=excluded.fulfillment_json,"
                    "version=payment_offers.version+1,updated_at=CURRENT_TIMESTAMP",
                    (
                        offer_ref, secrets.token_urlsafe(16), f"اشتراک جزوات ترم {term}",
                        "دسترسی ماهانه بر پایهٔ ماه شمسی؛ خرید وسط ماه تا پایان همان ماه معتبر است.",
                        int(updated["monthlyPriceRials"]), offer_status,
                        json.dumps(normalize_audience({"mode": "all"}), separators=(",", ":")),
                        available_from, "", 0, 0,
                        json.dumps({"kind": "term_subscription", "term": term}, separators=(",", ":")),
                    ),
                )
                self._term_access_audit(
                    "policy-updated", term=term, actor_user_id=actor_user_id, actor_platform=actor_platform,
                    before=current, after=updated, note=note,
                )
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise
        result = self.term_access_policy(term)
        if result is None:
            raise RuntimeError("Term access policy update was not persisted")
        return result

    def begin_term_subscription_checkout(
        self,
        *,
        request_id: str,
        platform: str,
        platform_user_id: int,
        subject_key: str,
        student_number: str,
        display_name: str,
        term: int,
        billing_period: str,
        amount_rials: int,
        offer_ref: str,
        offer_version: int,
    ) -> dict:
        period = billing_period_from_key(billing_period)
        if period.term != int(term) or not subject_key or int(platform_user_id) <= 0:
            raise ValueError("Invalid subscription checkout")
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                self.payment_connection.execute(
                    "INSERT OR IGNORE INTO term_subscription_checkouts(request_id,platform,platform_user_id,subject_key,"
                    "student_number,display_name,term,billing_period,amount_rials,offer_ref,offer_version) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        str(request_id)[:80], str(platform)[:16], int(platform_user_id), str(subject_key)[:96],
                        normalize_student_number(student_number), " ".join(str(display_name).split())[:160], int(term),
                        period.key, int(amount_rials), str(offer_ref)[:80], max(1, int(offer_version)),
                    ),
                )
                row = self.payment_connection.execute(
                    "SELECT id,request_id,platform,platform_user_id,subject_key,student_number,display_name,term,"
                    "billing_period,amount_rials,offer_ref,offer_version,status,order_token,verified_delivery_id,"
                    "verified_at,created_at,updated_at FROM term_subscription_checkouts "
                    "WHERE platform=? AND platform_user_id=? AND term=? AND billing_period=?",
                    (str(platform)[:16], int(platform_user_id), int(term), period.key),
                ).fetchone()
                checkout = self._term_checkout_payload(row)
                if checkout is None or checkout["subjectKey"] != str(subject_key):
                    raise ValueError("Subscription checkout identity conflict")
                self.payment_connection.commit()
                return checkout
            except Exception:
                self.payment_connection.rollback()
                raise

    def bind_term_subscription_order(self, request_id: str, order_token: str) -> dict:
        token = str(order_token).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,46}", token):
            raise ValueError("Invalid subscription order token")
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                row = self.payment_connection.execute(
                    "SELECT order_token FROM term_subscription_checkouts WHERE request_id=?", (str(request_id),)
                ).fetchone()
                if row is None or (str(row[0]) and str(row[0]) != token):
                    raise ValueError("Subscription order binding conflict")
                self.payment_connection.execute(
                    "UPDATE term_subscription_checkouts SET order_token=?,status=CASE WHEN status='created' THEN 'bound' "
                    "ELSE status END,updated_at=CURRENT_TIMESTAMP WHERE request_id=?",
                    (token, str(request_id)),
                )
                row = self.payment_connection.execute(
                    "SELECT id,request_id,platform,platform_user_id,subject_key,student_number,display_name,term,"
                    "billing_period,amount_rials,offer_ref,offer_version,status,order_token,verified_delivery_id,"
                    "verified_at,created_at,updated_at FROM term_subscription_checkouts WHERE request_id=?",
                    (str(request_id),),
                ).fetchone()
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise
        result = self._term_checkout_payload(row)
        if result is None:
            raise RuntimeError("Subscription checkout binding was not persisted")
        return result

    def term_subscription_checkout_by_order(self, order_token: str) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT id,request_id,platform,platform_user_id,subject_key,student_number,display_name,term,"
                "billing_period,amount_rials,offer_ref,offer_version,status,order_token,verified_delivery_id,"
                "verified_at,created_at,updated_at FROM term_subscription_checkouts WHERE order_token=?",
                (str(order_token),),
            ).fetchone()
        return self._term_checkout_payload(row)

    def activate_paid_term_subscription(
        self,
        *,
        order_token: str,
        delivery_id: str,
        platform: str,
        platform_user_id: int,
        amount_rials: int,
        verified_at: str,
        payment_order_ref: str = "",
    ) -> dict:
        verified = iso_utc(verified_at, allow_empty=False)
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                row = self.payment_connection.execute(
                    "SELECT id,request_id,platform,platform_user_id,subject_key,student_number,display_name,term,"
                    "billing_period,amount_rials,offer_ref,offer_version,status,order_token,verified_delivery_id,"
                    "verified_at,created_at,updated_at FROM term_subscription_checkouts WHERE order_token=?",
                    (str(order_token),),
                ).fetchone()
                checkout = self._term_checkout_payload(row)
                if checkout is None:
                    raise ValueError("Subscription checkout not found")
                if (
                    checkout["platform"] != str(platform)
                    or checkout["platformUserId"] != int(platform_user_id)
                    or checkout["amountRials"] != int(amount_rials)
                    or (
                        checkout["verifiedDeliveryId"]
                        and checkout["verifiedDeliveryId"] != str(delivery_id)
                        and checkout["status"] != "activated"
                    )
                ):
                    raise ValueError("Subscription payment snapshot mismatch")
                period = billing_period_from_key(checkout["billingPeriod"])
                entitlement_status = "active" if period.expires_at > datetime.now(timezone.utc) else "expired"
                cursor = self.payment_connection.execute(
                    "INSERT OR IGNORE INTO term_access_entitlements(subject_key,student_number,display_name,term,"
                    "access_type,billing_period,status,granted_at,expires_at,granted_by,granted_by_platform,"
                    "payment_order_token,payment_order_ref,note) VALUES(?,?,?,?,? ,?,?,?,?,0,'system',?,?,?)",
                    (
                        checkout["subjectKey"], checkout["studentNumber"], checkout["displayName"], checkout["term"],
                        "paid_subscription", checkout["billingPeriod"], entitlement_status, verified,
                        utc_iso(period.expires_at), str(order_token), str(payment_order_ref)[:80],
                        "provider-verified bot commerce payment",
                    ),
                )
                entitlement = self.payment_connection.execute(
                    "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                    "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                    "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE subject_key=? "
                    "AND term=? AND access_type='paid_subscription' AND billing_period=?",
                    (checkout["subjectKey"], checkout["term"], checkout["billingPeriod"]),
                ).fetchone()
                payload = self._term_entitlement_payload(entitlement)
                if payload is None:
                    raise RuntimeError("Paid subscription entitlement was not persisted")
                self.payment_connection.execute(
                    "UPDATE term_subscription_checkouts SET status='activated',"
                    "verified_delivery_id=CASE WHEN verified_delivery_id='' THEN ? ELSE verified_delivery_id END,verified_at=?,"
                    "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (str(delivery_id)[:100], verified, checkout["id"]),
                )
                if cursor.rowcount:
                    self._term_access_audit(
                        "subscription-payment", term=checkout["term"], subject_key=checkout["subjectKey"],
                        entitlement_id=payload["id"], after=payload,
                        note=f"period:{checkout['billingPeriod']}",
                    )
                    self._term_access_audit(
                        "entitlement-activated", term=checkout["term"], subject_key=checkout["subjectKey"],
                        entitlement_id=payload["id"], after=payload,
                    )
                self.payment_connection.commit()
                return payload
            except Exception:
                self.payment_connection.rollback()
                raise

    def begin_ai_booklet_checkout(
        self,
        *,
        request_id: str,
        platform: str,
        platform_user_id: int,
        subject_key: str,
        student_number: str,
        display_name: str,
        term: int,
        course_code: str,
        course_tag: str,
        session_no: int,
        amount_rials: int,
        offer_ref: str,
        offer_version: int = 1,
    ) -> dict:
        term_value = int(term)
        session_value = int(session_no)
        course = str(course_code or "").strip()
        expected_offer = ai_booklet_offer_ref(term_value, course, session_value)
        if (
            not 1 <= term_value <= 12
            or not 1 <= session_value <= 40
            or not course
            or not str(subject_key or "").strip()
            or int(platform_user_id) <= 0
            or int(amount_rials) != AI_BOOKLET_PRICE_RIALS
            or str(offer_ref) != expected_offer
        ):
            raise ValueError("Invalid AI booklet checkout")
        request = str(request_id)[:80]
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                self.payment_connection.execute(
                    "INSERT OR IGNORE INTO ai_booklet_checkouts("
                    "request_id,platform,platform_user_id,subject_key,student_number,display_name,term,"
                    "course_code,course_tag,session_no,amount_rials,offer_ref,offer_version) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        request, str(platform)[:16], int(platform_user_id), str(subject_key)[:96],
                        normalize_student_number(student_number), " ".join(str(display_name).split())[:160],
                        term_value, course[:80], str(course_tag)[:80], session_value,
                        AI_BOOKLET_PRICE_RIALS, expected_offer, max(1, int(offer_version)),
                    ),
                )
                row = self.payment_connection.execute(
                    "SELECT id,request_id,platform,platform_user_id,subject_key,student_number,display_name,"
                    "term,course_code,course_tag,session_no,amount_rials,offer_ref,offer_version,status,"
                    "order_token,verified_delivery_id,verified_at,created_at,updated_at "
                    "FROM ai_booklet_checkouts WHERE platform=? AND platform_user_id=? AND term=? "
                    "AND course_code=? AND session_no=?",
                    (str(platform)[:16], int(platform_user_id), term_value, course, session_value),
                ).fetchone()
                checkout = self._ai_booklet_checkout_payload(row)
                if (
                    checkout is None
                    or checkout["subjectKey"] != str(subject_key)
                    or checkout["requestId"] != request
                    or checkout["amountRials"] != AI_BOOKLET_PRICE_RIALS
                    or checkout["offerRef"] != expected_offer
                ):
                    raise ValueError("AI booklet checkout identity conflict")
                self.payment_connection.commit()
                return checkout
            except Exception:
                self.payment_connection.rollback()
                raise

    def bind_ai_booklet_order(self, request_id: str, order_token: str) -> dict:
        token = str(order_token).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,46}", token):
            raise ValueError("Invalid AI booklet order token")
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                row = self.payment_connection.execute(
                    "SELECT order_token FROM ai_booklet_checkouts WHERE request_id=?",
                    (str(request_id),),
                ).fetchone()
                if row is None or (str(row[0]) and str(row[0]) != token):
                    raise ValueError("AI booklet order binding conflict")
                self.payment_connection.execute(
                    "UPDATE ai_booklet_checkouts SET order_token=?,"
                    "status=CASE WHEN status='created' THEN 'bound' ELSE status END,"
                    "updated_at=CURRENT_TIMESTAMP WHERE request_id=?",
                    (token, str(request_id)),
                )
                row = self.payment_connection.execute(
                    "SELECT id,request_id,platform,platform_user_id,subject_key,student_number,display_name,"
                    "term,course_code,course_tag,session_no,amount_rials,offer_ref,offer_version,status,"
                    "order_token,verified_delivery_id,verified_at,created_at,updated_at "
                    "FROM ai_booklet_checkouts WHERE request_id=?",
                    (str(request_id),),
                ).fetchone()
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise
        result = self._ai_booklet_checkout_payload(row)
        if result is None:
            raise RuntimeError("AI booklet checkout binding was not persisted")
        return result

    def ai_booklet_checkout_by_order(self, order_token: str) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT id,request_id,platform,platform_user_id,subject_key,student_number,display_name,"
                "term,course_code,course_tag,session_no,amount_rials,offer_ref,offer_version,status,"
                "order_token,verified_delivery_id,verified_at,created_at,updated_at "
                "FROM ai_booklet_checkouts WHERE order_token=?",
                (str(order_token),),
            ).fetchone()
        return self._ai_booklet_checkout_payload(row)

    def ai_booklet_entitlement(
        self,
        subject_key: str,
        *,
        term: int,
        course_code: str,
        session_no: int,
    ) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT id,subject_key,student_number,display_name,term,course_code,course_tag,session_no,"
                "amount_rials,granted_at,payment_order_token,payment_order_ref,created_at,updated_at "
                "FROM ai_booklet_entitlements WHERE subject_key=? AND term=? AND course_code=? AND session_no=?",
                (str(subject_key), int(term), str(course_code), int(session_no)),
            ).fetchone()
        return self._ai_booklet_entitlement_payload(row)

    def ai_booklet_entitled_sessions(
        self,
        subject_key: str,
        *,
        term: int,
        course_code: str,
    ) -> set[int]:
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT session_no FROM ai_booklet_entitlements "
                "WHERE subject_key=? AND term=? AND course_code=? ORDER BY session_no",
                (str(subject_key), int(term), str(course_code)),
            ).fetchall()
        return {int(row[0]) for row in rows if 1 <= int(row[0]) <= 40}

    def has_ai_booklet_access(
        self,
        subject_key: str,
        *,
        term: int,
        course_code: str,
        session_no: int,
    ) -> bool:
        return self.ai_booklet_entitlement(
            subject_key,
            term=term,
            course_code=course_code,
            session_no=session_no,
        ) is not None

    def activate_paid_ai_booklet(
        self,
        *,
        order_token: str,
        delivery_id: str,
        platform: str,
        platform_user_id: int,
        amount_rials: int,
        verified_at: str,
        payment_order_ref: str = "",
    ) -> dict:
        verified = iso_utc(verified_at, allow_empty=False)
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                row = self.payment_connection.execute(
                    "SELECT id,request_id,platform,platform_user_id,subject_key,student_number,display_name,"
                    "term,course_code,course_tag,session_no,amount_rials,offer_ref,offer_version,status,"
                    "order_token,verified_delivery_id,verified_at,created_at,updated_at "
                    "FROM ai_booklet_checkouts WHERE order_token=?",
                    (str(order_token),),
                ).fetchone()
                checkout = self._ai_booklet_checkout_payload(row)
                if checkout is None:
                    raise ValueError("AI booklet checkout not found")
                expected_offer = ai_booklet_offer_ref(
                    checkout["term"], checkout["courseCode"], checkout["sessionNo"]
                )
                if (
                    checkout["platform"] != str(platform)
                    or checkout["platformUserId"] != int(platform_user_id)
                    or checkout["amountRials"] != AI_BOOKLET_PRICE_RIALS
                    or int(amount_rials) != AI_BOOKLET_PRICE_RIALS
                    or checkout["offerRef"] != expected_offer
                    or (
                        checkout["verifiedDeliveryId"]
                        and checkout["verifiedDeliveryId"] != str(delivery_id)
                        and checkout["status"] != "activated"
                    )
                ):
                    raise ValueError("AI booklet payment snapshot mismatch")
                self.payment_connection.execute(
                    "INSERT OR IGNORE INTO ai_booklet_entitlements("
                    "subject_key,student_number,display_name,term,course_code,course_tag,session_no,"
                    "amount_rials,paid_amount_rials,granted_at,payment_order_token,payment_order_ref) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        checkout["subjectKey"], checkout["studentNumber"], checkout["displayName"],
                        checkout["term"], checkout["courseCode"], checkout["courseTag"],
                        checkout["sessionNo"], AI_BOOKLET_PRICE_RIALS, AI_BOOKLET_PRICE_RIALS,
                        verified, str(order_token), str(payment_order_ref)[:80],
                    ),
                )
                row = self.payment_connection.execute(
                    "SELECT id,subject_key,student_number,display_name,term,course_code,course_tag,session_no,"
                    "amount_rials,granted_at,payment_order_token,payment_order_ref,created_at,updated_at "
                    "FROM ai_booklet_entitlements WHERE subject_key=? AND term=? AND course_code=? "
                    "AND session_no=?",
                    (
                        checkout["subjectKey"], checkout["term"], checkout["courseCode"],
                        checkout["sessionNo"],
                    ),
                ).fetchone()
                entitlement = self._ai_booklet_entitlement_payload(row)
                if entitlement is None:
                    raise RuntimeError("AI booklet entitlement was not persisted")
                self.payment_connection.execute(
                    "UPDATE ai_booklet_checkouts SET status='activated',"
                    "verified_delivery_id=CASE WHEN verified_delivery_id='' THEN ? ELSE verified_delivery_id END,"
                    "verified_at=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (str(delivery_id)[:100], verified, checkout["id"]),
                )
                self.payment_connection.commit()
                return entitlement
            except Exception:
                self.payment_connection.rollback()
                raise

    def expire_term_entitlements(self, *, now: datetime | None = None) -> int:
        current = now or datetime.now(timezone.utc)
        threshold = utc_iso(current)
        with self._lock:
            # Runs on every access check: take the shared write lock only when
            # something really expired.
            if self.payment_connection.execute(
                "SELECT 1 FROM term_access_entitlements WHERE status='active' AND expires_at!='' "
                "AND expires_at<=? LIMIT 1", (threshold,),
            ).fetchone() is None:
                return 0
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                rows = self.payment_connection.execute(
                    "SELECT id,subject_key,term FROM term_access_entitlements WHERE status='active' AND expires_at!='' "
                    "AND expires_at<=?", (threshold,),
                ).fetchall()
                for entitlement_id, subject_key, term in rows:
                    self.payment_connection.execute(
                        "UPDATE term_access_entitlements SET status='expired',updated_at=CURRENT_TIMESTAMP WHERE id=?",
                        (int(entitlement_id),),
                    )
                    self._term_access_audit(
                        "entitlement-expired", term=int(term), subject_key=str(subject_key),
                        entitlement_id=int(entitlement_id),
                    )
                self.payment_connection.commit()
                return len(rows)
            except Exception:
                self.payment_connection.rollback()
                raise

    def term_access_decision(self, subject_key: str, term: int, *, now: datetime | None = None) -> dict:
        policy = self.term_access_policy(term)
        current = now or datetime.now(timezone.utc)
        if policy is None or not bool(policy.get("enabled")) or str(policy.get("mode") or "open") != "subscription":
            return {"allowed": True, "reason": "open-policy", "accessPath": "open", "policy": policy}
        if not policy_is_effective(policy, current):
            return {
                "allowed": False,
                "reason": "subscription-not-started",
                "accessPath": "none",
                "policy": policy,
                "period": None,
            }
        if not subject_key:
            return {"allowed": False, "reason": "canonical-identity-required", "accessPath": "none", "policy": policy}
        self.expire_term_entitlements(now=current)
        period = billing_period_for(term, current)
        with self._lock:
            paid = self.payment_connection.execute(
                "SELECT 1 FROM term_access_entitlements WHERE subject_key=? AND term=? AND access_type='paid_subscription' "
                "AND billing_period=? AND status='active' AND expires_at>? LIMIT 1",
                (str(subject_key), int(term), period.key, utc_iso(current)),
            ).fetchone() is not None
            complimentary_row = self.payment_connection.execute(
                "SELECT billing_period,note FROM term_access_entitlements WHERE subject_key=? AND term=? "
                "AND access_type='complimentary' AND status='active' AND (expires_at='' OR expires_at>?) "
                "ORDER BY CASE WHEN billing_period='' THEN 0 ELSE 1 END, updated_at DESC LIMIT 1",
                (str(subject_key), int(term), utc_iso(current)),
            ).fetchone()
            complimentary = complimentary_row is not None
            latest_payment_row = self.payment_connection.execute(
                "SELECT billing_period,granted_at,expires_at,payment_order_ref FROM term_access_entitlements "
                "WHERE subject_key=? AND term=? AND access_type='paid_subscription' "
                "ORDER BY granted_at DESC,id DESC LIMIT 1",
                (str(subject_key), int(term)),
            ).fetchone()
        latest_payment = None
        if latest_payment_row is not None:
            latest_payment = {
                "billingPeriod": str(latest_payment_row[0]),
                "paidAt": str(latest_payment_row[1]),
                "expiresAt": str(latest_payment_row[2]),
                "paymentOrderRef": str(latest_payment_row[3]),
            }
        access_path = "both" if paid and complimentary else "paid" if paid else "complimentary" if complimentary else "none"
        complimentary_source = ""
        if complimentary_row is not None:
            note = str(complimentary_row[1] or "")
            complimentary_source = "booklet-system" if note.startswith("booklet-system:auto-monthly") else "manual"
        return {
            "allowed": bool(paid or complimentary), "reason": "entitled" if paid or complimentary else "subscription-required",
            "accessPath": access_path, "paidValid": paid, "complimentaryValid": complimentary,
            "complimentarySource": complimentary_source,
            "billingPeriod": period.key, "period": period, "policy": policy,
            "latestPayment": latest_payment,
        }

    def ensure_automatic_booklet_entitlement(
        self,
        *,
        student_number: str,
        display_name: str,
        term: int = 7,
        now: datetime | None = None,
    ) -> dict | None:
        identity = subscription_identity_from_directory(
            {"studentNumber": student_number, "name": display_name}
        )
        if identity is None:
            return None
        current = now or datetime.now(timezone.utc)
        policy = self.term_access_policy(term)
        if policy is None or not policy_is_effective(policy, current):
            return None
        period = billing_period_for(term, current)
        granted = utc_iso(current)
        expires = utc_iso(period.expires_at)
        marker = "booklet-system:auto-monthly"
        with self._lock:
            # Called on every booklet tap; an unchanged active grant needs no write.
            current_grant = self._term_entitlement_payload(self.payment_connection.execute(
                "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE subject_key=? "
                "AND term=? AND access_type='complimentary' AND billing_period=?",
                (identity.subject_key, int(term), period.key),
            ).fetchone())
            if (
                current_grant is not None
                and current_grant.get("status") == "active"
                and current_grant.get("expiresAt") == expires
                and current_grant.get("studentNumber") == identity.student_number
                and current_grant.get("displayName") == identity.display_name
                and current_grant.get("note") == marker
            ):
                return current_grant
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                previous = self.payment_connection.execute(
                    "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                    "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                    "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE subject_key=? "
                    "AND term=? AND access_type='complimentary' AND billing_period=?",
                    (identity.subject_key, int(term), period.key),
                ).fetchone()
                before = self._term_entitlement_payload(previous)
                self.payment_connection.execute(
                    "INSERT INTO term_access_entitlements(subject_key,student_number,display_name,term,access_type,"
                    "billing_period,status,granted_at,expires_at,granted_by,granted_by_platform,note) "
                    "VALUES(?,?,?,?, 'complimentary',?, 'active',?,?,0,'system',?) "
                    "ON CONFLICT(subject_key,term,access_type,billing_period) DO UPDATE SET "
                    "student_number=excluded.student_number,display_name=excluded.display_name,status='active',"
                    "expires_at=excluded.expires_at,granted_by=0,granted_by_platform='system',"
                    "revoked_at='',revoked_by=0,revoked_by_platform='',note=excluded.note,updated_at=CURRENT_TIMESTAMP",
                    (
                        identity.subject_key,
                        identity.student_number,
                        identity.display_name,
                        int(term),
                        period.key,
                        granted,
                        expires,
                        marker,
                    ),
                )
                row = self.payment_connection.execute(
                    "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                    "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                    "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE subject_key=? "
                    "AND term=? AND access_type='complimentary' AND billing_period=?",
                    (identity.subject_key, int(term), period.key),
                ).fetchone()
                after = self._term_entitlement_payload(row)
                assert after is not None
                changed = (
                    before is None
                    or before.get("status") != "active"
                    or before.get("expiresAt") != after.get("expiresAt")
                    or before.get("studentNumber") != after.get("studentNumber")
                    or before.get("displayName") != after.get("displayName")
                    or before.get("note") != marker
                )
                if changed:
                    self._term_access_audit(
                        "booklet-system-auto-grant",
                        term=int(term),
                        subject_key=identity.subject_key,
                        entitlement_id=int(after["id"]),
                        before=before,
                        after=after,
                        note=marker,
                    )
                self.payment_connection.commit()
                return after
            except Exception:
                self.payment_connection.rollback()
                raise

    def revoke_automatic_booklet_entitlement(
        self,
        *,
        student_number: str,
        term: int = 7,
        now: datetime | None = None,
    ) -> bool:
        identity = subscription_identity_from_directory(
            {"studentNumber": student_number}
        )
        if identity is None:
            return False
        current = now or datetime.now(timezone.utc)
        policy = self.term_access_policy(term)
        if policy is None or not policy_is_effective(policy, current):
            return False
        period = billing_period_for(term, current)
        with self._lock:
            if self.payment_connection.execute(
                "SELECT 1 FROM term_access_entitlements WHERE subject_key=? AND term=? "
                "AND access_type='complimentary' AND billing_period=? AND status='active' "
                "AND note LIKE 'booklet-system:auto-monthly%' LIMIT 1",
                (identity.subject_key, int(term), period.key),
            ).fetchone() is None:
                return False
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                row = self.payment_connection.execute(
                    "SELECT id FROM term_access_entitlements WHERE subject_key=? AND term=? "
                    "AND access_type='complimentary' AND billing_period=? AND status='active' "
                    "AND note LIKE 'booklet-system:auto-monthly%' LIMIT 1",
                    (identity.subject_key, int(term), period.key),
                ).fetchone()
                if row is None:
                    self.payment_connection.rollback()
                    return False
                entitlement_id = int(row[0])
                self.payment_connection.execute(
                    "UPDATE term_access_entitlements SET status='revoked',revoked_at=CURRENT_TIMESTAMP,"
                    "revoked_by=0,revoked_by_platform='system',updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (entitlement_id,),
                )
                self._term_access_audit(
                    "booklet-system-auto-revoke",
                    term=int(term),
                    subject_key=identity.subject_key,
                    entitlement_id=entitlement_id,
                    note="booklet-system:auto-monthly membership removed",
                )
                self.payment_connection.commit()
                return True
            except Exception:
                self.payment_connection.rollback()
                raise

    def sync_automatic_booklet_entitlements(
        self,
        eligible: list[dict],
        *,
        term: int = 7,
        now: datetime | None = None,
    ) -> dict:
        current = now or datetime.now(timezone.utc)
        policy = self.term_access_policy(term)
        if policy is None or not policy_is_effective(policy, current):
            return {"effective": False, "eligible": 0, "active": 0, "revoked": 0}
        identities: dict[str, SubscriptionIdentity] = {}
        for item in eligible:
            identity = subscription_identity_from_directory(item)
            if identity is not None:
                identities[identity.subject_key] = identity
        for identity in identities.values():
            self.ensure_automatic_booklet_entitlement(
                student_number=identity.student_number,
                display_name=identity.display_name,
                term=term,
                now=current,
            )
        period = billing_period_for(term, current)
        revoked = 0
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                rows = self.payment_connection.execute(
                    "SELECT id,subject_key FROM term_access_entitlements WHERE term=? AND access_type='complimentary' "
                    "AND billing_period=? AND status='active' AND note LIKE 'booklet-system:auto-monthly%'",
                    (int(term), period.key),
                ).fetchall()
                for entitlement_id, subject_key in rows:
                    if str(subject_key) in identities:
                        continue
                    self.payment_connection.execute(
                        "UPDATE term_access_entitlements SET status='revoked',revoked_at=CURRENT_TIMESTAMP,"
                        "revoked_by=0,revoked_by_platform='system',updated_at=CURRENT_TIMESTAMP WHERE id=?",
                        (int(entitlement_id),),
                    )
                    self._term_access_audit(
                        "booklet-system-auto-revoke",
                        term=int(term),
                        subject_key=str(subject_key),
                        entitlement_id=int(entitlement_id),
                        note="booklet-system:auto-monthly membership removed",
                    )
                    revoked += 1
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise
        return {
            "effective": True,
            "billingPeriod": period.key,
            "eligible": len(identities),
            "active": len(identities),
            "revoked": revoked,
        }

    def term_subject_entitlement_status(
        self, *, student_number: str, term: int, now: datetime | None = None
    ) -> dict:
        identity = subscription_identity_from_directory({"studentNumber": student_number})
        if identity is None:
            return {"paidValid": False, "complimentaryValid": False, "accessPath": "none"}
        current = now or datetime.now(timezone.utc)
        self.expire_term_entitlements(now=current)
        period = billing_period_for(term, current)
        with self._lock:
            paid = self.payment_connection.execute(
                "SELECT 1 FROM term_access_entitlements WHERE subject_key=? AND term=? AND access_type='paid_subscription' "
                "AND billing_period=? AND status='active' AND expires_at>? LIMIT 1",
                (identity.subject_key, int(term), period.key, utc_iso(current)),
            ).fetchone() is not None
            complimentary = self.payment_connection.execute(
                "SELECT 1 FROM term_access_entitlements WHERE subject_key=? AND term=? AND access_type='complimentary' "
                "AND status='active' AND (expires_at='' OR expires_at>?) LIMIT 1",
                (identity.subject_key, int(term), utc_iso(current)),
            ).fetchone() is not None
        return {
            "paidValid": paid, "complimentaryValid": complimentary,
            "accessPath": "both" if paid and complimentary else "paid" if paid else "complimentary" if complimentary else "none",
            "billingPeriod": period.key,
        }

    def grant_complimentary_term_access(
        self,
        *,
        term: int,
        student_number: str,
        display_name: str,
        actor_user_id: int,
        actor_platform: str,
        note: str = "",
        expires_at: str = "",
    ) -> dict:
        identity = subscription_identity_from_directory({"studentNumber": student_number, "name": display_name})
        if identity is None:
            raise ValueError("Canonical student number is required")
        expiry = iso_utc(expires_at) if expires_at else ""
        granted = utc_iso(datetime.now(timezone.utc))
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                previous = self.payment_connection.execute(
                    "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                    "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                    "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE subject_key=? "
                    "AND term=? AND access_type='complimentary' AND billing_period=''",
                    (identity.subject_key, int(term)),
                ).fetchone()
                before = self._term_entitlement_payload(previous)
                self.payment_connection.execute(
                    "INSERT INTO term_access_entitlements(subject_key,student_number,display_name,term,access_type,"
                    "billing_period,status,granted_at,expires_at,granted_by,granted_by_platform,note) "
                    "VALUES(?,?,?,?, 'complimentary','', 'active',?,?,?,?,?) ON CONFLICT(subject_key,term,access_type,billing_period) "
                    "DO UPDATE SET student_number=excluded.student_number,display_name=excluded.display_name,status='active',"
                    "granted_at=excluded.granted_at,expires_at=excluded.expires_at,granted_by=excluded.granted_by,"
                    "granted_by_platform=excluded.granted_by_platform,revoked_at='',revoked_by=0,revoked_by_platform='',"
                    "note=excluded.note,updated_at=CURRENT_TIMESTAMP",
                    (
                        identity.subject_key, identity.student_number, identity.display_name, int(term), granted, expiry,
                        int(actor_user_id), str(actor_platform)[:16], " ".join(str(note).split())[:240],
                    ),
                )
                row = self.payment_connection.execute(
                    "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                    "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                    "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE subject_key=? "
                    "AND term=? AND access_type='complimentary' AND billing_period=''",
                    (identity.subject_key, int(term)),
                ).fetchone()
                after = self._term_entitlement_payload(row)
                assert after is not None
                self._term_access_audit(
                    "complimentary-grant", term=int(term), subject_key=identity.subject_key,
                    entitlement_id=after["id"], actor_user_id=actor_user_id, actor_platform=actor_platform,
                    before=before, after=after, note=note,
                )
                self.payment_connection.commit()
                return after
            except Exception:
                self.payment_connection.rollback()
                raise

    def complimentary_term_access(self, term: int, *, include_revoked: bool = False) -> list[dict]:
        clause = "" if include_revoked else " AND status='active'"
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE term=? "
                "AND access_type='complimentary' AND billing_period=''" + clause + " ORDER BY updated_at DESC",
                (int(term),),
            ).fetchall()
        return [dict(value) for row in rows if (value := self._term_entitlement_payload(row)) is not None]

    def complimentary_term_access_by_id(self, entitlement_id: int) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE id=? "
                "AND access_type='complimentary' AND status='active'",
                (int(entitlement_id),),
            ).fetchone()
        return self._term_entitlement_payload(row)

    def revoke_complimentary_term_access(
        self,
        entitlement_id: int,
        *,
        actor_user_id: int,
        actor_platform: str,
        note: str = "",
    ) -> dict | None:
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                row = self.payment_connection.execute(
                    "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                    "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                    "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE id=? "
                    "AND access_type='complimentary'", (int(entitlement_id),),
                ).fetchone()
                before = self._term_entitlement_payload(row)
                if before is None:
                    self.payment_connection.rollback()
                    return None
                self.payment_connection.execute(
                    "UPDATE term_access_entitlements SET status='revoked',revoked_at=CURRENT_TIMESTAMP,revoked_by=?,"
                    "revoked_by_platform=?,note=CASE WHEN ?!='' THEN ? ELSE note END,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (int(actor_user_id), str(actor_platform)[:16], str(note), " ".join(str(note).split())[:240], int(entitlement_id)),
                )
                row = self.payment_connection.execute(
                    "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                    "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                    "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE id=?",
                    (int(entitlement_id),),
                ).fetchone()
                after = self._term_entitlement_payload(row)
                assert after is not None
                self._term_access_audit(
                    "complimentary-revoke", term=after["term"], subject_key=after["subjectKey"],
                    entitlement_id=after["id"], actor_user_id=actor_user_id, actor_platform=actor_platform,
                    before=before, after=after, note=note,
                )
                self.payment_connection.commit()
                return after
            except Exception:
                self.payment_connection.rollback()
                raise

    def term_subscription_report(self, term: int, *, billing_period: str = "", now: datetime | None = None) -> dict:
        current = now or datetime.now(timezone.utc)
        period = billing_period_from_key(billing_period) if billing_period else billing_period_for(term, current)
        previous_key = period.previous_key
        with self._lock:
            paid_subjects = {str(row[0]) for row in self.payment_connection.execute(
                "SELECT subject_key FROM term_access_entitlements WHERE term=? AND access_type='paid_subscription' "
                "AND billing_period=? AND status IN ('active','expired')", (int(term), period.key),
            ).fetchall()}
            previous_subjects = {str(row[0]) for row in self.payment_connection.execute(
                "SELECT subject_key FROM term_access_entitlements WHERE term=? AND access_type='paid_subscription' "
                "AND billing_period=?", (int(term), previous_key),
            ).fetchall()}
            complimentary_subjects = {str(row[0]) for row in self.payment_connection.execute(
                "SELECT subject_key FROM term_access_entitlements WHERE term=? AND access_type='complimentary' "
                "AND status='active' AND (expires_at='' OR expires_at>?)", (int(term), utc_iso(current)),
            ).fetchall()}
            revenue = int(self.payment_connection.execute(
                "SELECT COALESCE(SUM(amount_rials),0) FROM term_subscription_checkouts WHERE term=? "
                "AND billing_period=? AND status='activated'", (int(term), period.key),
            ).fetchone()[0])
            revoked = int(self.payment_connection.execute(
                "SELECT COUNT(*) FROM term_access_entitlements WHERE term=? AND access_type='complimentary' AND status='revoked'",
                (int(term),),
            ).fetchone()[0])
            first_time = 0
            for subject in paid_subjects:
                earlier = self.payment_connection.execute(
                    "SELECT 1 FROM term_access_entitlements WHERE subject_key=? AND term=? AND access_type='paid_subscription' "
                    "AND billing_period<? LIMIT 1", (subject, int(term), period.key),
                ).fetchone()
                first_time += int(earlier is None)
        renewed = len(paid_subjects & previous_subjects)
        return {
            "term": int(term), "billingPeriod": period.key, "period": period,
            "paidSubscribers": len(paid_subjects), "complimentary": len(complimentary_subjects),
            "totalActiveAccess": len(paid_subjects | complimentary_subjects), "revenueRials": revenue,
            "unpaidPreviousSubscribers": len(previous_subjects - paid_subjects - complimentary_subjects),
            "renewalRate": (renewed / len(previous_subjects)) if previous_subjects else 0.0,
            "newSubscribers": first_time, "revokedComplimentary": revoked,
        }

    def booklet_sales_report(self, term: int = 7, *, now: datetime | None = None) -> dict:
        current = now or datetime.now(timezone.utc)
        period = billing_period_for(int(term), current)
        start = utc_iso(period.starts_at)
        end = utc_iso(period.expires_at)
        with self._lock:
            ai_total = self.payment_connection.execute(
                "SELECT COUNT(*),COUNT(DISTINCT subject_key),"
                "COALESCE(SUM(CASE WHEN paid_amount_rials>=0 THEN paid_amount_rials ELSE amount_rials END),0),"
                "COUNT(DISTINCT course_code || ':' || session_no) "
                "FROM ai_booklet_entitlements WHERE term=?",
                (int(term),),
            ).fetchone()
            ai_current = self.payment_connection.execute(
                "SELECT COUNT(*),COUNT(DISTINCT subject_key),"
                "COALESCE(SUM(CASE WHEN paid_amount_rials>=0 THEN paid_amount_rials ELSE amount_rials END),0) "
                "FROM ai_booklet_entitlements WHERE term=? AND granted_at>=? AND granted_at<?",
                (int(term), start, end),
            ).fetchone()
            ai_items = self.payment_connection.execute(
                "SELECT course_code,course_tag,session_no,COUNT(*),COUNT(DISTINCT subject_key),"
                "COALESCE(SUM(CASE WHEN paid_amount_rials>=0 THEN paid_amount_rials ELSE amount_rials END),0),"
                "MAX(granted_at) FROM ai_booklet_entitlements WHERE term=? "
                "GROUP BY course_code,course_tag,session_no "
                "ORDER BY COUNT(*) DESC,"
                "SUM(CASE WHEN paid_amount_rials>=0 THEN paid_amount_rials ELSE amount_rials END) DESC,"
                "MAX(granted_at) DESC LIMIT 20",
                (int(term),),
            ).fetchall()

            subscription_total = self.payment_connection.execute(
                "SELECT COUNT(*),COUNT(DISTINCT subject_key),COALESCE(SUM(amount_rials),0),"
                "COUNT(DISTINCT billing_period) "
                "FROM term_subscription_checkouts WHERE term=? AND status='activated'",
                (int(term),),
            ).fetchone()
            subscription_current = self.payment_connection.execute(
                "SELECT COUNT(*),COUNT(DISTINCT subject_key),COALESCE(SUM(amount_rials),0) "
                "FROM term_subscription_checkouts WHERE term=? AND billing_period=? AND status='activated'",
                (int(term), period.key),
            ).fetchone()
            period_rows = self.payment_connection.execute(
                "SELECT billing_period,COUNT(*),COUNT(DISTINCT subject_key),COALESCE(SUM(amount_rials),0) "
                "FROM term_subscription_checkouts WHERE term=? AND status='activated' "
                "GROUP BY billing_period ORDER BY billing_period DESC LIMIT 6",
                (int(term),),
            ).fetchall()

        ai_breakdown = [
            {
                "courseCode": str(row[0]),
                "courseTag": str(row[1]),
                "sessionNo": int(row[2]),
                "salesCount": int(row[3]),
                "uniqueBuyers": int(row[4]),
                "revenueRials": int(row[5]),
                "lastSaleAt": str(row[6] or ""),
            }
            for row in ai_items
        ]
        periods = []
        for row in period_rows:
            key = str(row[0])
            try:
                label = billing_period_from_key(key).month_label
            except ValueError:
                label = key
            periods.append({
                "billingPeriod": key,
                "periodLabel": label,
                "salesCount": int(row[1]),
                "uniqueBuyers": int(row[2]),
                "revenueRials": int(row[3]),
            })
        return {
            "term": int(term),
            "currentPeriod": period.key,
            "currentPeriodLabel": period.month_label,
            "aiBooklets": {
                "totalSales": int(ai_total[0]),
                "uniqueBuyers": int(ai_total[1]),
                "revenueRials": int(ai_total[2]),
                "soldItems": int(ai_total[3]),
                "currentSales": int(ai_current[0]),
                "currentUniqueBuyers": int(ai_current[1]),
                "currentRevenueRials": int(ai_current[2]),
                "items": ai_breakdown,
            },
            "subscriptions": {
                "totalSales": int(subscription_total[0]),
                "uniqueBuyers": int(subscription_total[1]),
                "revenueRials": int(subscription_total[2]),
                "periodsSold": int(subscription_total[3]),
                "currentSales": int(subscription_current[0]),
                "currentUniqueBuyers": int(subscription_current[1]),
                "currentRevenueRials": int(subscription_current[2]),
                "periods": periods,
            },
        }

    def claim_term_renewal_notices(
        self, *, platform: str, now: datetime | None = None, limit: int = 20
    ) -> list[dict]:
        current = now or datetime.now(timezone.utc)
        local_jalali = billing_period_for(DEFAULT_TERM, current)
        # Renewal reminders are intentionally bounded to the first three Solar
        # Hijri days instead of running throughout the month.
        _year, _month, local_day = gregorian_to_jalali(current.astimezone(tehran_timezone()).date())
        if not 1 <= local_day <= 3:
            return []
        claimed: list[dict] = []
        for policy in self.term_access_policies():
            if len(claimed) >= max(1, int(limit)) or not policy_is_effective(policy, current):
                continue
            if not policy.get("renewalRemindersEnabled"):
                continue
            period = billing_period_for(int(policy["term"]), current)
            with self._lock:
                rows = self.payment_connection.execute(
                    "SELECT DISTINCT c.platform_user_id,c.subject_key,c.display_name FROM term_subscription_checkouts c "
                    "WHERE c.platform=? AND c.term=? AND c.billing_period=? AND c.status='activated' "
                    "AND NOT EXISTS(SELECT 1 FROM term_access_entitlements e WHERE e.subject_key=c.subject_key AND e.term=c.term "
                    "AND e.status='active' AND ((e.access_type='paid_subscription' AND e.billing_period=?) "
                    "OR (e.access_type='complimentary' AND (e.expires_at='' OR e.expires_at>?)))) LIMIT ?",
                    (
                        str(platform), int(policy["term"]), period.previous_key, period.key, utc_iso(current),
                        max(1, int(limit)) - len(claimed),
                    ),
                ).fetchall()
                for platform_user_id, subject_key, display_name in rows:
                    cursor = self.payment_connection.execute(
                        "INSERT OR IGNORE INTO term_subscription_renewal_notices(term,billing_period,platform,"
                        "platform_user_id,subject_key) VALUES(?,?,?,?,?)",
                        (int(policy["term"]), period.key, str(platform), int(platform_user_id), str(subject_key)),
                    )
                    if not cursor.rowcount:
                        cursor = self.payment_connection.execute(
                            "UPDATE term_subscription_renewal_notices SET status='sending',attempts=attempts+1,"
                            "last_error='',updated_at=CURRENT_TIMESTAMP WHERE term=? AND billing_period=? AND platform=? "
                            "AND platform_user_id=? AND status='failed' AND attempts<5 "
                            "AND updated_at<datetime('now','-30 minutes')",
                            (int(policy["term"]), period.key, str(platform), int(platform_user_id)),
                        )
                    if cursor.rowcount:
                        claimed.append({
                            "term": int(policy["term"]), "billingPeriod": period.key, "period": period,
                            "platformUserId": int(platform_user_id), "subjectKey": str(subject_key),
                            "displayName": str(display_name),
                        })
                self.payment_connection.commit()
        return claimed

    def finish_term_renewal_notice(
        self, *, term: int, billing_period: str, platform: str, platform_user_id: int,
        sent: bool, error: str = "",
    ) -> None:
        with self._lock:
            self.payment_connection.execute(
                "UPDATE term_subscription_renewal_notices SET status=?,last_error=?,updated_at=CURRENT_TIMESTAMP "
                "WHERE term=? AND billing_period=? AND platform=? AND platform_user_id=?",
                (
                    "sent" if sent else "failed", "" if sent else str(error)[:80], int(term),
                    str(billing_period), str(platform), int(platform_user_id),
                ),
            )
            self.payment_connection.commit()

    def term_access_export_rows(self, term: int, *, now: datetime | None = None) -> list[dict]:
        current = now or datetime.now(timezone.utc)
        period = billing_period_for(term, current)
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT id,subject_key,student_number,display_name,term,access_type,billing_period,status,granted_at,"
                "expires_at,granted_by,granted_by_platform,payment_order_token,payment_order_ref,revoked_at,revoked_by,"
                "revoked_by_platform,note,created_at,updated_at FROM term_access_entitlements WHERE term=? AND "
                "((access_type='paid_subscription' AND billing_period=?) OR access_type='complimentary') "
                "ORDER BY access_type,display_name,student_number",
                (int(term), period.key),
            ).fetchall()
        return [dict(value) for row in rows if (value := self._term_entitlement_payload(row)) is not None]

    @staticmethod
    def _normalize_paid_file_asset(asset: dict) -> dict:
        allowed_methods = {
            "sendDocument", "sendAudio", "sendVoice", "sendVideo",
            "sendAnimation", "sendPhoto", "sendVideoNote", "sendSticker",
        }
        method = str(asset.get("telegramMethod") or "").strip()
        file_id = str(asset.get("fileId") or "").strip()
        source_chat_id = int(asset.get("sourceChatId") or 0)
        source_message_id = int(asset.get("sourceMessageId") or 0)
        if (
            str(asset.get("sourcePlatform") or "telegram") != "telegram"
            or method not in allowed_methods
            or not file_id
            or source_chat_id == 0
            or source_message_id <= 0
        ):
            raise ValueError("Invalid paid file asset")
        return {
            "sourcePlatform": "telegram",
            "sourceChatId": source_chat_id,
            "sourceMessageId": source_message_id,
            "telegramMethod": method,
            "fileId": file_id[:2048],
            "fileUniqueId": str(asset.get("fileUniqueId") or "").strip()[:160],
            "fileName": " ".join(str(asset.get("fileName") or "").split())[:180],
            "mimeType": " ".join(str(asset.get("mimeType") or "").split())[:120],
            "fileSize": max(0, int(asset.get("fileSize") or 0)),
            "mediaLabel": " ".join(str(asset.get("mediaLabel") or "فایل").split())[:80] or "فایل",
        }

    @staticmethod
    def _paid_file_asset_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        return {
            "id": int(row[0]),
            "assetRef": str(row[1]),
            "sourceType": "paid_file",
            "sourcePlatform": str(row[2]),
            "sourceChatId": int(row[3]),
            "sourceMessageId": int(row[4]),
            "telegramMethod": str(row[5]),
            "fileId": str(row[6]),
            "fileUniqueId": str(row[7]),
            "fileName": str(row[8]),
            "mimeType": str(row[9]),
            "fileSize": int(row[10]),
            "caption": str(row[11]),
            "mediaLabel": str(row[12]),
            "contentKind": "paid_file",
            "active": bool(row[13]),
            "createdAt": str(row[14]),
            "updatedAt": str(row[15]),
        }

    def create_payment_offer(
        self,
        title: str,
        amount_rials: int,
        description: str = "",
        *,
        status: str = "active",
        audience: dict | None = None,
        available_from: str = "",
        expires_at: str = "",
        capacity: int = 0,
        max_per_user: int = 1,
        allow_multiple: bool = False,
        fulfillment: dict | None = None,
        paid_file_asset: dict | None = None,
        actor_user_id: int = 0,
        actor_platform: str = "system",
    ) -> dict:
        clean_title = " ".join(title.split())[:160]
        clean_description = " ".join(description.split())[:360]
        if not clean_title or amount_rials < 10000 or amount_rials > 100000000000:
            raise ValueError("Invalid payment offer")
        normalized_status = {"inactive": "paused", "deleted": "archived"}.get(status, status)
        if normalized_status not in {"draft", "scheduled", "active", "paused", "expired", "archived"}:
            raise ValueError("Invalid payment offer status")
        normalized_audience = normalize_audience(audience or {"mode": "all"})
        available = iso_utc(available_from)
        expires = iso_utc(expires_at)
        if available and expires and available >= expires:
            raise ValueError("Invalid product availability window")
        capacity = max(0, min(1_000_000, int(capacity)))
        max_per_user = max(0, min(10_000, int(max_per_user)))
        allow_multiple = bool(allow_multiple) and paid_file_asset is None and str(dict(fulfillment or {}).get("kind") or "") != "paid_file"
        if allow_multiple and max_per_user == 1:
            max_per_user = 0
        normalized_asset = self._normalize_paid_file_asset(paid_file_asset) if isinstance(paid_file_asset, dict) else None
        if normalized_asset is not None and normalized_asset["sourceChatId"] < 0:
            # Private-channel paid artifacts must be backed by an active,
            # unambiguous indexed source; never trust guessed Telegram IDs.
            with self._lock:
                source = self.connection.execute(
                    "SELECT id FROM protected_media_sources WHERE source_chat_id=? "
                    "AND source_message_id=? AND file_id=? AND file_unique_id=? "
                    "AND content_kind IN ('dentnote','flashcard','fast_review') AND active=1 LIMIT 1",
                    (normalized_asset["sourceChatId"], normalized_asset["sourceMessageId"],
                     normalized_asset["fileId"], normalized_asset["fileUniqueId"]),
                ).fetchone()
            if source is None or not normalized_asset["fileUniqueId"]:
                raise ValueError("Paid study artifact must match an active private source")
        asset_ref = secrets.token_urlsafe(18) if normalized_asset is not None else ""
        effective_fulfillment = dict(fulfillment or {})
        if normalized_asset is not None:
            effective_fulfillment = {
                "kind": "paid_file",
                "assetRef": asset_ref,
                "action": f"paid-file-get:{asset_ref}",
                "text": "فایل را همین‌جا در ربات تلگرام دریافت می‌کنی.",
                "fileName": normalized_asset["fileName"],
                "mediaLabel": normalized_asset["mediaLabel"],
            }
        offer_ref = secrets.token_urlsafe(18)
        share_token = secrets.token_urlsafe(16)
        with self._lock:
            try:
                cursor = self.payment_connection.execute(
                    "INSERT INTO payment_offers(ref,share_token,title,description,amount_rials,status,audience_json,"
                    "available_from,expires_at,capacity,max_per_user,fulfillment_json,allow_multiple) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        offer_ref, share_token, clean_title, clean_description, int(amount_rials), normalized_status,
                        json.dumps(normalized_audience, separators=(",", ":")), available, expires, capacity,
                        max_per_user, json.dumps(effective_fulfillment, ensure_ascii=False, separators=(",", ":")),
                        int(allow_multiple),
                    ),
                )
                if normalized_asset is not None:
                    self.payment_connection.execute(
                        "INSERT INTO paid_file_assets("
                        "ref,source_platform,source_chat_id,source_message_id,telegram_method,file_id,file_unique_id,"
                        "file_name,mime_type,file_size,caption,media_label"
                        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            asset_ref, "telegram", normalized_asset["sourceChatId"], normalized_asset["sourceMessageId"],
                            normalized_asset["telegramMethod"], normalized_asset["fileId"], normalized_asset["fileUniqueId"],
                            normalized_asset["fileName"], normalized_asset["mimeType"], normalized_asset["fileSize"],
                            clean_title, normalized_asset["mediaLabel"],
                        ),
                    )
                row = self.payment_connection.execute(
                    f"SELECT {PAYMENT_OFFER_COLUMNS} FROM payment_offers WHERE id=?",
                    (cursor.lastrowid,),
                ).fetchone()
                item = dict(self._offer_payload(row) or {})
                self._payment_audit(
                    "file-product-created" if normalized_asset is not None else "product-created",
                    actor_user_id=actor_user_id, actor_platform=actor_platform,
                    offer_ref=offer_ref, after=item,
                )
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise
        return item

    def paid_file_asset(self, asset_ref: str, *, require_active: bool = True) -> dict | None:
        query = (
            "SELECT id,ref,source_platform,source_chat_id,source_message_id,telegram_method,file_id,"
            "file_unique_id,file_name,mime_type,file_size,caption,media_label,active,created_at,updated_at "
            "FROM paid_file_assets WHERE ref=?"
        )
        if require_active:
            query += " AND active=1"
        with self._lock:
            row = self.payment_connection.execute(query, (str(asset_ref),)).fetchone()
        return self._paid_file_asset_payload(row)

    def paid_file_asset_for_source(self, source: dict) -> dict | None:
        """Resolve a shared session source to its one canonical priced asset.

        One DentNote PDF may be indexed under many sessions. Its Telegram
        file_unique_id, not the session number, is the product identity.
        Multiple conflicting assets are rejected rather than guessed.
        """
        unique_id = str(source.get("fileUniqueId") or "").strip()
        if not unique_id:
            return None
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT id,ref,source_platform,source_chat_id,source_message_id,telegram_method,file_id,"
                "file_unique_id,file_name,mime_type,file_size,caption,media_label,active,created_at,updated_at "
                "FROM paid_file_assets WHERE file_unique_id=? AND active=1",
                (unique_id,),
            ).fetchall()
        if len(rows) > 1:
            # The owner sold this file again after archiving the first sale: the
            # asset that still has an open sale is the product.
            sellable = self._assets_with_open_sale({str(row[1]) for row in rows})
            rows = [row for row in rows if str(row[1]) in sellable]
        return self._paid_file_asset_payload(rows[0]) if len(rows) == 1 else None

    def _assets_with_open_sale(self, asset_refs: set[str]) -> set[str]:
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT fulfillment_json FROM payment_offers WHERE status!='archived'"
            ).fetchall()
        found: set[str] = set()
        for (raw,) in rows:
            try:
                fulfillment = json.loads(str(raw) or "{}")
            except json.JSONDecodeError:
                continue
            if isinstance(fulfillment, dict) and str(fulfillment.get("assetRef") or "") in asset_refs:
                found.add(str(fulfillment["assetRef"]))
        return found

    def is_active_dentnote_asset(self, asset: dict, *, expected_source_chat_id: int) -> bool:
        """Confirm a paid PDF is exactly an active DentNote from our source channel.

        File name/title are never authoritative. A match must include immutable
        Telegram file identity and the precise original source message.
        """
        if (
            str(asset.get("contentKind") or "") != "paid_file"
            or str(asset.get("sourcePlatform") or "") != "telegram"
            or int(expected_source_chat_id) >= 0
            or int(asset.get("sourceChatId") or 0) != int(expected_source_chat_id)
            or int(asset.get("sourceMessageId") or 0) <= 0
            or str(asset.get("telegramMethod") or "") != "sendDocument"
            or str(asset.get("mimeType") or "").lower() != "application/pdf"
            or not str(asset.get("fileId") or "").strip()
            or not str(asset.get("fileUniqueId") or "").strip()
            or asset.get("active") is not True
        ):
            return False
        with self._lock:
            match = self.connection.execute(
                "SELECT 1 FROM protected_media_sources WHERE active=1 "
                "AND content_kind='dentnote' AND telegram_method='sendDocument' "
                "AND mime_type='application/pdf' AND source_chat_id=? "
                "AND source_message_id=? AND file_unique_id=? LIMIT 1",
                (
                    int(expected_source_chat_id),
                    int(asset["sourceMessageId"]),
                    str(asset["fileUniqueId"]),
                ),
            ).fetchone()
        return match is not None

    def paid_file_asset_by_id(self, asset_id: int) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT id,ref,source_platform,source_chat_id,source_message_id,telegram_method,file_id,"
                "file_unique_id,file_name,mime_type,file_size,caption,media_label,active,created_at,updated_at "
                "FROM paid_file_assets WHERE id=? AND active=1",
                (int(asset_id),),
            ).fetchone()
        return self._paid_file_asset_payload(row)

    def paid_file_offer_refs(self, asset_ref: str) -> list[str]:
        refs: list[str] = []
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT ref,fulfillment_json FROM payment_offers ORDER BY id DESC"
            ).fetchall()
        for ref, raw in rows:
            try:
                fulfillment = json.loads(str(raw) or "{}")
            except json.JSONDecodeError:
                continue
            if (
                isinstance(fulfillment, dict)
                and str(fulfillment.get("kind") or "") == "paid_file"
                and str(fulfillment.get("assetRef") or "") == str(asset_ref)
            ):
                refs.append(str(ref))
        return refs

    def payment_offers(self, *, include_inactive: bool = False) -> list[dict]:
        query = (
            f"SELECT {PAYMENT_OFFER_COLUMNS} FROM payment_offers "
            + ("WHERE status!='archived' " if include_inactive else "WHERE status IN ('active','scheduled','expired') ")
            + "ORDER BY id DESC LIMIT 500"
        )
        with self._lock:
            rows = self.payment_connection.execute(query).fetchall()
        items = [dict(value) for row in rows if (value := self._offer_payload(row)) is not None]
        return items if include_inactive else [item for item in items if item["effectiveStatus"] == "active"]

    def payment_offer(self, offer_ref: str, *, require_active: bool = True) -> dict | None:
        query = (
            f"SELECT {PAYMENT_OFFER_COLUMNS} FROM payment_offers WHERE ref=?"
        )
        query += " AND status!='archived'"
        with self._lock:
            row = self.payment_connection.execute(query, (offer_ref,)).fetchone()
        item = self._offer_payload(row)
        return item if item is not None and (not require_active or item["effectiveStatus"] == "active") else None

    def payment_offer_by_share_token(self, token: str) -> dict | None:
        if len(str(token)) < 16:
            return None
        with self._lock:
            row = self.payment_connection.execute(
                f"SELECT {PAYMENT_OFFER_COLUMNS} FROM payment_offers WHERE share_token=? AND status!='archived'",
                (str(token),),
            ).fetchone()
        return self._offer_payload(row)

    def saved_audience_members(self, refs: list[str]) -> list[str]:
        cleaned = [str(value) for value in refs if str(value)]
        if not cleaned:
            return []
        placeholders = ",".join("?" for _ in cleaned)
        with self._lock:
            rows = self.payment_connection.execute(
                f"SELECT members_json FROM payment_audiences WHERE ref IN ({placeholders})", cleaned
            ).fetchall()
        members: list[str] = []
        for row in rows:
            try:
                values = json.loads(str(row[0]))
            except json.JSONDecodeError:
                values = []
            for value in values if isinstance(values, list) else []:
                student = normalize_student_number(value)
                if student and student not in members:
                    members.append(student)
        return members

    def eligible_payment_offers(self, identity: dict, *, via_link: bool = False) -> list[dict]:
        result: list[dict] = []
        for item in self.payment_offers(include_inactive=True):
            if str(dict(item.get("fulfillment") or {}).get("kind") or "") == "term_subscription":
                continue
            audience = dict(item.get("audience") or {})
            members = self.saved_audience_members(list(audience.get("listRefs") or []))
            if product_eligibility(item, identity, via_link=via_link, saved_members=members).allowed:
                result.append(item)
        return result

    def payment_offer_for_user(self, offer_ref: str, identity: dict, *, via_link: bool = False) -> dict | None:
        item = self.payment_offer(offer_ref, require_active=False)
        if item is None or str(dict(item.get("fulfillment") or {}).get("kind") or "") == "term_subscription":
            return None
        audience = dict(item.get("audience") or {})
        members = self.saved_audience_members(list(audience.get("listRefs") or []))
        decision = product_eligibility(item, identity, via_link=via_link, saved_members=members)
        return item if decision.allowed else None

    def commerce_cart(self, subject_key: str) -> dict:
        key = str(subject_key).strip()
        if not key:
            return {"subjectKey": "", "items": [], "discountCode": "", "version": 0}
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT subject_key,student_number,display_name,items_json,discount_code,version,created_at,updated_at "
                "FROM commerce_carts WHERE subject_key=?",
                (key,),
            ).fetchone()
        if row is None:
            return {"subjectKey": key, "items": [], "discountCode": "", "version": 0}
        try:
            raw_items = json.loads(str(row[3]) or "[]")
        except json.JSONDecodeError:
            raw_items = []
        items: list[dict] = []
        for raw in raw_items if isinstance(raw_items, list) else []:
            try:
                item = normalize_cart_item(raw)
            except (TypeError, ValueError):
                continue
            if cart_item_key(item) not in {cart_item_key(existing) for existing in items}:
                items.append(item)
        return {
            "subjectKey": str(row[0]),
            "studentNumber": str(row[1] or ""),
            "displayName": str(row[2] or ""),
            "items": items[:CART_MAX_ITEMS],
            "discountCode": str(row[4] or ""),
            "version": int(row[5] or 0),
            "createdAt": str(row[6] or ""),
            "updatedAt": str(row[7] or ""),
        }

    def commerce_cart_add(
        self,
        *,
        subject_key: str,
        student_number: str,
        display_name: str,
        item: dict,
    ) -> dict:
        key = str(subject_key).strip()
        if not key:
            raise ValueError("Canonical commerce identity is required")
        normalized = normalize_cart_item(item)
        normalized_key = cart_item_key(normalized)
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                row = self.payment_connection.execute(
                    "SELECT items_json,discount_code,version FROM commerce_carts WHERE subject_key=?",
                    (key,),
                ).fetchone()
                try:
                    current = json.loads(str(row[0]) or "[]") if row else []
                except json.JSONDecodeError:
                    current = []
                items: list[dict] = []
                seen: set[str] = set()
                for raw in current if isinstance(current, list) else []:
                    try:
                        value = normalize_cart_item(raw)
                        value_key = cart_item_key(value)
                    except (TypeError, ValueError):
                        continue
                    if value_key in seen:
                        continue
                    seen.add(value_key)
                    items.append(value)
                if normalized_key not in seen:
                    if len(items) >= CART_MAX_ITEMS:
                        raise ValueError("Cart item limit reached")
                    items.append(normalized)
                payload = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
                self.payment_connection.execute(
                    "INSERT INTO commerce_carts(subject_key,student_number,display_name,items_json) VALUES(?,?,?,?) "
                    "ON CONFLICT(subject_key) DO UPDATE SET student_number=excluded.student_number,"
                    "display_name=excluded.display_name,items_json=excluded.items_json,"
                    "version=commerce_carts.version+1,updated_at=CURRENT_TIMESTAMP",
                    (
                        key,
                        normalize_student_number(student_number),
                        " ".join(str(display_name).split())[:160],
                        payload,
                    ),
                )
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise
        return self.commerce_cart(key)

    def commerce_cart_remove(self, subject_key: str, item_key: str) -> dict:
        key = str(subject_key).strip()
        target = str(item_key).strip()
        for _attempt in range(5):
            cart = self.commerce_cart(key)
            items = [item for item in cart.get("items", []) if cart_item_key(item) != target]
            with self._lock:
                # The other messenger may add an item meanwhile; never write over it.
                changed = self.payment_connection.execute(
                    "UPDATE commerce_carts SET items_json=?,discount_code=CASE WHEN ?=0 THEN '' ELSE discount_code END,"
                    "version=version+1,updated_at=CURRENT_TIMESTAMP WHERE subject_key=? AND version=?",
                    (
                        json.dumps(items, ensure_ascii=False, separators=(",", ":")),
                        len(items),
                        key,
                        int(cart.get("version") or 0),
                    ),
                ).rowcount
                self.payment_connection.commit()
            if changed:
                break
        return self.commerce_cart(key)

    def commerce_cart_clear(self, subject_key: str) -> dict:
        key = str(subject_key).strip()
        with self._lock:
            self.payment_connection.execute(
                "UPDATE commerce_carts SET items_json='[]',discount_code='',version=version+1,"
                "updated_at=CURRENT_TIMESTAMP WHERE subject_key=?",
                (key,),
            )
            self.payment_connection.commit()
        return self.commerce_cart(key)

    def commerce_cart_set_discount(self, subject_key: str, code: str) -> dict:
        key = str(subject_key).strip()
        normalized = normalize_discount_code(code)
        with self._lock:
            self.payment_connection.execute(
                "UPDATE commerce_carts SET discount_code=?,version=version+1,updated_at=CURRENT_TIMESTAMP "
                "WHERE subject_key=?",
                (normalized, key),
            )
            self.payment_connection.commit()
        return self.commerce_cart(key)

    @staticmethod
    def _commerce_discount_payload(row: sqlite3.Row | tuple | None) -> dict | None:
        if row is None:
            return None
        expires_at = str(row[7] or "")
        active = bool(int(row[8] or 0))
        if expires_at:
            try:
                active = active and datetime.fromisoformat(expires_at.replace("Z", "+00:00")) > datetime.now(timezone.utc)
            except ValueError:
                active = False
        return {
            "id": int(row[0]),
            "ref": str(row[1]),
            "code": str(row[2]),
            "kind": str(row[3]),
            "amount": int(row[4]),
            "minSubtotalRials": int(row[5]),
            "maxUses": int(row[6]),
            "expiresAt": expires_at,
            "active": active,
            "configuredActive": bool(int(row[8] or 0)),
            "createdBy": int(row[9] or 0),
            "createdByPlatform": str(row[10] or ""),
            "createdAt": str(row[11] or ""),
            "updatedAt": str(row[12] or ""),
        }

    def commerce_discount_code(self, code: str, *, require_active: bool = True) -> dict | None:
        try:
            normalized = normalize_discount_code(code)
        except ValueError:
            return None
        if not normalized:
            return None
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT id,ref,code,kind,amount,min_subtotal_rials,max_uses,expires_at,active,"
                "created_by,created_by_platform,created_at,updated_at FROM commerce_discount_codes WHERE code=?",
                (normalized,),
            ).fetchone()
        item = self._commerce_discount_payload(row)
        if item is None or (require_active and not item["active"]):
            return None
        return item

    def commerce_discount_codes(self) -> list[dict]:
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT id,ref,code,kind,amount,min_subtotal_rials,max_uses,expires_at,active,"
                "created_by,created_by_platform,created_at,updated_at FROM commerce_discount_codes "
                "ORDER BY id DESC LIMIT 200"
            ).fetchall()
        return [item for row in rows if (item := self._commerce_discount_payload(row)) is not None]

    def create_commerce_discount_code(
        self,
        *,
        kind: str,
        amount: int,
        min_subtotal_rials: int = 0,
        max_uses: int = 0,
        expires_at: str = "",
        actor_user_id: int,
        actor_platform: str,
    ) -> dict:
        discount_kind = str(kind).strip().lower()
        value = int(amount)
        if discount_kind not in {"percent", "fixed"}:
            raise ValueError("Invalid discount kind")
        if (discount_kind == "percent" and not 1 <= value <= 90) or (
            discount_kind == "fixed" and not 10000 <= value <= 100000000000
        ):
            raise ValueError("Invalid discount amount")
        minimum = max(0, int(min_subtotal_rials))
        uses = max(0, min(1000000, int(max_uses)))
        expiry = iso_utc(expires_at) if str(expires_at).strip() else ""
        for _attempt in range(10):
            code = "DENT" + secrets.token_hex(3).upper()
            ref = "discount_" + secrets.token_urlsafe(12).replace("-", "").replace("_", "")[:18]
            try:
                with self._lock:
                    self.payment_connection.execute(
                        "INSERT INTO commerce_discount_codes(ref,code,kind,amount,min_subtotal_rials,max_uses,"
                        "expires_at,created_by,created_by_platform) VALUES(?,?,?,?,?,?,?,?,?)",
                        (
                            ref,
                            code,
                            discount_kind,
                            value,
                            minimum,
                            uses,
                            expiry,
                            int(actor_user_id),
                            str(actor_platform)[:16],
                        ),
                    )
                    self.payment_connection.commit()
                item = self.commerce_discount_code(code, require_active=False)
                if item is None:
                    raise RuntimeError("Discount code was not persisted")
                return item
            except sqlite3.IntegrityError:
                continue
        raise RuntimeError("Discount code generation failed")

    def set_commerce_discount_code_active(self, code: str, active: bool) -> dict | None:
        try:
            normalized = normalize_discount_code(code)
        except ValueError:
            return None
        with self._lock:
            self.payment_connection.execute(
                "UPDATE commerce_discount_codes SET active=?,updated_at=CURRENT_TIMESTAMP WHERE code=?",
                (1 if active else 0, normalized),
            )
            self.payment_connection.commit()
        return self.commerce_discount_code(normalized, require_active=False)

    def record_commerce_cart_checkout(
        self,
        *,
        request_id: str,
        order_token: str,
        platform: str,
        platform_user_id: int,
        subject_key: str,
        student_number: str,
        display_name: str,
        items: list[dict],
        subtotal_rials: int,
        discount_code: str,
        discount_amount_rials: int,
        amount_rials: int,
    ) -> dict:
        token = str(order_token).strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{20,120}", token) is None:
            raise ValueError("Invalid cart order token")
        if not items or len(items) > CHECKOUT_MAX_ITEMS:
            raise ValueError("Invalid cart checkout items")
        request = str(request_id).strip()[:100]
        if not request:
            raise ValueError("Invalid cart checkout request")
        normalized_code = normalize_discount_code(discount_code)
        payload = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                existing = self.payment_connection.execute(
                    "SELECT order_token,subject_key,items_json,amount_rials FROM commerce_cart_checkouts "
                    "WHERE request_id=? OR order_token=? LIMIT 1",
                    (request, token),
                ).fetchone()
                if existing is not None:
                    if (
                        str(existing[0]) != token
                        or str(existing[1]) != str(subject_key)
                        or str(existing[2]) != payload
                        or int(existing[3]) != int(amount_rials)
                    ):
                        raise ValueError("Cart checkout binding conflict")
                else:
                    self.payment_connection.execute(
                        "INSERT INTO commerce_cart_checkouts(request_id,order_token,platform,platform_user_id,"
                        "subject_key,student_number,display_name,items_json,subtotal_rials,discount_code,"
                        "discount_amount_rials,amount_rials) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            request,
                            token,
                            str(platform)[:16],
                            int(platform_user_id),
                            str(subject_key)[:96],
                            normalize_student_number(student_number),
                            " ".join(str(display_name).split())[:160],
                            payload,
                            max(0, int(subtotal_rials)),
                            normalized_code,
                            max(0, int(discount_amount_rials)),
                            max(0, int(amount_rials)),
                        ),
                    )
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise
        result = self.commerce_cart_checkout_by_order(token)
        if result is None:
            raise RuntimeError("Cart checkout was not persisted")
        return result

    def commerce_cart_checkout_by_order(self, order_token: str) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT id,request_id,order_token,platform,platform_user_id,subject_key,student_number,"
                "display_name,items_json,subtotal_rials,discount_code,discount_amount_rials,amount_rials,"
                "status,verified_delivery_id,verified_at,created_at,updated_at "
                "FROM commerce_cart_checkouts WHERE order_token=?",
                (str(order_token),),
            ).fetchone()
        if row is None:
            return None
        try:
            items = json.loads(str(row[8]) or "[]")
        except json.JSONDecodeError:
            items = []
        return {
            "id": int(row[0]),
            "requestId": str(row[1]),
            "orderToken": str(row[2]),
            "platform": str(row[3]),
            "platformUserId": int(row[4]),
            "subjectKey": str(row[5]),
            "studentNumber": str(row[6]),
            "displayName": str(row[7]),
            "items": [dict(item) for item in items if isinstance(item, dict)],
            "subtotalRials": int(row[9]),
            "discountCode": str(row[10]),
            "discountAmountRials": int(row[11]),
            "amountRials": int(row[12]),
            "status": str(row[13]),
            "verifiedDeliveryId": str(row[14]),
            "verifiedAt": str(row[15]),
            "createdAt": str(row[16]),
            "updatedAt": str(row[17]),
        }

    def latest_bound_commerce_cart_checkout(self, subject_key: str) -> dict | None:
        key = str(subject_key).strip()
        if not key:
            return None
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT order_token FROM commerce_cart_checkouts "
                "WHERE subject_key=? AND status='bound' ORDER BY id DESC LIMIT 1",
                (key,),
            ).fetchone()
        return self.commerce_cart_checkout_by_order(str(row[0])) if row is not None else None

    def activate_commerce_cart_checkout(
        self,
        *,
        order_token: str,
        delivery_id: str,
        platform: str,
        platform_user_id: int,
        amount_rials: int,
        verified_at: str,
        payment_order_ref: str = "",
    ) -> dict:
        verified = iso_utc(verified_at, allow_empty=False)
        with self._lock:
            try:
                self.payment_connection.execute("BEGIN IMMEDIATE")
                row = self.payment_connection.execute(
                    "SELECT id,request_id,order_token,platform,platform_user_id,subject_key,student_number,"
                    "display_name,items_json,subtotal_rials,discount_code,discount_amount_rials,amount_rials,"
                    "status,verified_delivery_id,verified_at,created_at,updated_at "
                    "FROM commerce_cart_checkouts WHERE order_token=?",
                    (str(order_token),),
                ).fetchone()
                if row is None:
                    raise ValueError("Cart checkout not found")
                try:
                    items = json.loads(str(row[8]) or "[]")
                except json.JSONDecodeError as error:
                    raise ValueError("Cart checkout items are corrupt") from error
                if (
                    str(row[3]) != str(platform)
                    or int(row[4]) != int(platform_user_id)
                    or int(row[12]) != int(amount_rials)
                    or (str(row[14]) and str(row[14]) != str(delivery_id) and str(row[13]) != "activated")
                ):
                    raise ValueError("Cart payment snapshot mismatch")
                subject_key = str(row[5])
                student_number = str(row[6])
                display_name = str(row[7])
                for raw in items if isinstance(items, list) else []:
                    if not isinstance(raw, dict):
                        continue
                    kind = str(raw.get("kind") or "")
                    item_key = str(raw.get("itemKey") or "")
                    if not item_key:
                        continue
                    if kind == "ai_booklet":
                        term = int(raw.get("term") or 0)
                        course_code = str(raw.get("courseCode") or "")
                        course_tag = str(raw.get("courseTag") or "")
                        session_no = int(raw.get("sessionNo") or 0)
                        paid_token = str(order_token) + ":" + hashlib.sha256(item_key.encode("utf-8")).hexdigest()[:12]
                        self.payment_connection.execute(
                            "INSERT OR IGNORE INTO ai_booklet_entitlements("
                            "subject_key,student_number,display_name,term,course_code,course_tag,session_no,"
                            "amount_rials,paid_amount_rials,granted_at,payment_order_token,payment_order_ref) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                subject_key,
                                student_number,
                                display_name,
                                term,
                                course_code,
                                course_tag,
                                session_no,
                                max(AI_BOOKLET_PRICE_RIALS, int(raw.get("amountRials") or 0)),
                                max(
                                    0,
                                    int(
                                        raw["paidAmountRials"]
                                        if "paidAmountRials" in raw
                                        else raw.get("amountRials") or 0
                                    ),
                                ),
                                verified,
                                paid_token,
                                str(payment_order_ref)[:80],
                            ),
                        )
                    elif kind == "term_subscription":
                        term = int(raw.get("term") or 0)
                        period = billing_period_from_key(str(raw.get("billingPeriod") or ""))
                        if period.term != term:
                            raise ValueError("Cart subscription period mismatch")
                        entitlement_status = (
                            "active"
                            if period.expires_at > datetime.now(timezone.utc)
                            else "expired"
                        )
                        self.payment_connection.execute(
                            "INSERT OR IGNORE INTO term_access_entitlements("
                            "subject_key,student_number,display_name,term,access_type,billing_period,status,"
                            "granted_at,expires_at,payment_order_token,payment_order_ref,note) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                subject_key,
                                student_number,
                                display_name,
                                term,
                                "paid_subscription",
                                period.key,
                                entitlement_status,
                                verified,
                                utc_iso(period.expires_at),
                                str(order_token),
                                str(payment_order_ref)[:80],
                                "provider-verified bot cart payment",
                            ),
                        )
                    self.payment_connection.execute(
                        "INSERT INTO commerce_cart_fulfillments(order_token,item_key,kind,status,detail_json) "
                        "VALUES(?,?,?,?,?) ON CONFLICT(order_token,item_key) DO UPDATE SET "
                        "status=CASE WHEN commerce_cart_fulfillments.status='complete' THEN 'complete' ELSE excluded.status END,"
                        "detail_json=excluded.detail_json,updated_at=CURRENT_TIMESTAMP",
                        (
                            str(order_token),
                            item_key,
                            kind,
                            "activated",
                            json.dumps({"verifiedAt": verified}, separators=(",", ":")),
                        ),
                    )
                self.payment_connection.execute(
                    "UPDATE commerce_cart_checkouts SET status='activated',"
                    "verified_delivery_id=CASE WHEN verified_delivery_id='' THEN ? ELSE verified_delivery_id END,"
                    "verified_at=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (str(delivery_id), verified, int(row[0])),
                )
                current = self.payment_connection.execute(
                    "SELECT items_json FROM commerce_carts WHERE subject_key=?",
                    (subject_key,),
                ).fetchone()
                if current is not None:
                    try:
                        current_items = json.loads(str(current[0]) or "[]")
                    except json.JSONDecodeError:
                        current_items = []
                    purchased_keys = {
                        str(item.get("itemKey") or "")
                        for item in items
                        if isinstance(item, dict) and str(item.get("itemKey") or "")
                    }
                    remaining = []
                    for raw in current_items if isinstance(current_items, list) else []:
                        try:
                            normalized = normalize_cart_item(raw)
                            key = cart_item_key(normalized)
                        except (TypeError, ValueError):
                            continue
                        if key not in purchased_keys:
                            remaining.append(normalized)
                    self.payment_connection.execute(
                        "UPDATE commerce_carts SET items_json=?,discount_code=CASE WHEN ?=0 THEN '' ELSE discount_code END,"
                        "version=version+1,updated_at=CURRENT_TIMESTAMP WHERE subject_key=?",
                        (
                            json.dumps(remaining, ensure_ascii=False, separators=(",", ":")),
                            len(remaining),
                            subject_key,
                        ),
                    )
                self.payment_connection.commit()
            except Exception:
                self.payment_connection.rollback()
                raise
        result = self.commerce_cart_checkout_by_order(str(order_token))
        if result is None:
            raise RuntimeError("Activated cart checkout disappeared")
        return result

    def commerce_cart_fulfillments(self, order_token: str) -> dict[str, dict]:
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT item_key,kind,status,detail_json,updated_at FROM commerce_cart_fulfillments "
                "WHERE order_token=? ORDER BY rowid",
                (str(order_token),),
            ).fetchall()
        result: dict[str, dict] = {}
        for row in rows:
            try:
                detail = json.loads(str(row[3]) or "{}")
            except json.JSONDecodeError:
                detail = {}
            result[str(row[0])] = {
                "kind": str(row[1]),
                "status": str(row[2]),
                "detail": detail if isinstance(detail, dict) else {},
                "updatedAt": str(row[4] or ""),
            }
        return result

    def mark_commerce_cart_fulfillment(
        self,
        order_token: str,
        item_key: str,
        *,
        kind: str,
        status: str,
        detail: dict | None = None,
    ) -> None:
        if status not in {"activated", "queued", "complete"}:
            raise ValueError("Invalid cart fulfillment status")
        with self._lock:
            self.payment_connection.execute(
                "INSERT INTO commerce_cart_fulfillments(order_token,item_key,kind,status,detail_json) "
                "VALUES(?,?,?,?,?) ON CONFLICT(order_token,item_key) DO UPDATE SET status=excluded.status,"
                "detail_json=excluded.detail_json,updated_at=CURRENT_TIMESTAMP",
                (
                    str(order_token),
                    str(item_key),
                    str(kind)[:32],
                    status,
                    json.dumps(dict(detail or {}), ensure_ascii=False, separators=(",", ":")),
                ),
            )
            self.payment_connection.commit()

    def set_payment_offer_status(
        self,
        offer_ref: str,
        status: str,
        *,
        actor_user_id: int = 0,
        actor_platform: str = "system",
    ) -> dict | None:
        status = {"inactive": "paused", "deleted": "archived"}.get(status, status)
        if status not in {"draft", "scheduled", "active", "paused", "expired", "archived"}:
            raise ValueError("Invalid payment offer status")
        with self._lock:
            before = self.payment_offer(offer_ref, require_active=False)
            if before is None or str(dict(before.get("fulfillment") or {}).get("kind") or "") == "term_subscription":
                return None
            self.payment_connection.execute(
                "UPDATE payment_offers SET status=?,version=version+1,updated_at=CURRENT_TIMESTAMP "
                "WHERE ref=? AND status!='archived'",
                (status, offer_ref),
            )
            after = self.payment_offer(offer_ref, require_active=False)
            self._payment_audit(
                "product-status-changed", actor_user_id=actor_user_id, actor_platform=actor_platform,
                offer_ref=offer_ref, before=before, after=after,
            )
            self.payment_connection.commit()
        return after

    def update_payment_offer(
        self,
        offer_ref: str,
        changes: dict,
        *,
        actor_user_id: int,
        actor_platform: str,
    ) -> dict | None:
        allowed = {
            "title": "title", "description": "description", "amountRials": "amount_rials",
            "audience": "audience_json", "availableFrom": "available_from", "expiresAt": "expires_at",
            "capacity": "capacity", "maxPurchasesPerUser": "max_per_user", "allowMultiple": "allow_multiple",
            "fulfillment": "fulfillment_json",
        }
        values: dict[str, object] = {}
        for key, column in allowed.items():
            if key not in changes:
                continue
            value = changes[key]
            if key == "title":
                value = " ".join(str(value).split())[:160]
                if len(str(value)) < 3:
                    raise ValueError("Invalid title")
            elif key == "description":
                value = " ".join(str(value).split())[:360]
            elif key == "amountRials":
                value = int(value)
                if int(value) < 10000 or int(value) > 100000000000:
                    raise ValueError("Invalid amount")
            elif key == "audience":
                value = json.dumps(normalize_audience(value), separators=(",", ":"))
            elif key in {"availableFrom", "expiresAt"}:
                value = iso_utc(str(value or ""))
            elif key in {"capacity", "maxPurchasesPerUser"}:
                value = max(0, min(1_000_000, int(value)))
            elif key == "allowMultiple":
                value = int(bool(value))
            elif key == "fulfillment":
                value = json.dumps(value if isinstance(value, dict) else {}, ensure_ascii=False, separators=(",", ":"))
            values[column] = value
        if not values:
            return self.payment_offer(offer_ref, require_active=False)
        with self._lock:
            before = self.payment_offer(offer_ref, require_active=False)
            if before is None or str(dict(before.get("fulfillment") or {}).get("kind") or "") == "term_subscription":
                return None
            target_multiple = bool(values.get("allow_multiple", before.get("allowMultiple", False)))
            if str(dict(before.get("fulfillment") or {}).get("kind") or "") == "paid_file" and target_multiple:
                raise ValueError("File sales cannot be multi-quantity")
            if not target_multiple and "allow_multiple" in values:
                values["max_per_user"] = 1
            if target_multiple and "allow_multiple" in values and "max_per_user" not in values:
                if int(before.get("maxPurchasesPerUser") or 0) == 1:
                    values["max_per_user"] = 0
            candidate_available = str(values.get("available_from", before.get("availableFrom") or ""))
            candidate_expires = str(values.get("expires_at", before.get("expiresAt") or ""))
            if candidate_available and candidate_expires and candidate_available >= candidate_expires:
                raise ValueError("Invalid availability window")
            assignments = ",".join(f"{column}=?" for column in values)
            self.payment_connection.execute(
                f"UPDATE payment_offers SET {assignments},version=version+1,updated_at=CURRENT_TIMESTAMP "
                "WHERE ref=? AND status!='archived'",
                (*values.values(), offer_ref),
            )
            after = self.payment_offer(offer_ref, require_active=False)
            self._payment_audit(
                "product-updated", actor_user_id=actor_user_id, actor_platform=actor_platform,
                offer_ref=offer_ref, before=before, after=after,
            )
            self.payment_connection.commit()
        return after

    def duplicate_payment_offer(self, offer_ref: str, *, actor_user_id: int, actor_platform: str) -> dict | None:
        source = self.payment_offer(offer_ref, require_active=False)
        if source is None or str(dict(source.get("fulfillment") or {}).get("kind") or "") == "term_subscription":
            return None
        return self.create_payment_offer(
            f"کپی {source['title']}"[:160], int(source["amountRials"]), str(source.get("description") or ""),
            status="draft", audience=dict(source.get("audience") or {}),
            available_from="", expires_at="", capacity=int(source.get("capacity") or 0),
            max_per_user=int(source.get("maxPurchasesPerUser") or 0) if source.get("allowMultiple") else 1,
            allow_multiple=bool(source.get("allowMultiple")),
            fulfillment=dict(source.get("fulfillment") or {}), actor_user_id=actor_user_id,
            actor_platform=actor_platform,
        )

    def rotate_payment_share_token(self, offer_ref: str, *, actor_user_id: int, actor_platform: str) -> dict | None:
        with self._lock:
            before = self.payment_offer(offer_ref, require_active=False)
            if before is None or str(dict(before.get("fulfillment") or {}).get("kind") or "") == "term_subscription":
                return None
            self.payment_connection.execute(
                "UPDATE payment_offers SET share_token=?,version=version+1,updated_at=CURRENT_TIMESTAMP WHERE ref=?",
                (secrets.token_urlsafe(16), offer_ref),
            )
            after = self.payment_offer(offer_ref, require_active=False)
            self._payment_audit(
                "share-token-rotated", actor_user_id=actor_user_id, actor_platform=actor_platform,
                offer_ref=offer_ref, before={"version": before["version"]}, after={"version": after["version"] if after else 0},
            )
            self.payment_connection.commit()
        return after

    def payment_product_summary(self) -> dict:
        items = self.payment_offers(include_inactive=True)
        return {
            "total": len(items),
            "active": sum(1 for item in items if item["effectiveStatus"] == "active"),
            "scheduled": sum(1 for item in items if item["effectiveStatus"] == "scheduled"),
            "paused": sum(1 for item in items if item["status"] == "paused"),
            "draft": sum(1 for item in items if item["status"] == "draft"),
        }

    def saved_payment_audiences(self) -> list[dict]:
        with self._lock:
            rows = self.payment_connection.execute(
                "SELECT ref,name,members_json,created_at,updated_at FROM payment_audiences ORDER BY id DESC"
            ).fetchall()
        result = []
        for row in rows:
            try:
                members = json.loads(str(row[2]))
            except json.JSONDecodeError:
                members = []
            normalized = [value for item in members if (value := normalize_student_number(item))] if isinstance(members, list) else []
            result.append({"ref": str(row[0]), "name": str(row[1]), "studentNumbers": normalized, "createdAt": str(row[3]), "updatedAt": str(row[4])})
        return result

    def save_payment_audience(
        self,
        name: str,
        student_numbers: list[str],
        *,
        actor_user_id: int,
        actor_platform: str,
        audience_ref: str = "",
    ) -> dict:
        clean_name = " ".join(str(name).split())[:80]
        members = list(dict.fromkeys(value for item in student_numbers if (value := normalize_student_number(item))))[:500]
        if len(clean_name) < 2 or not members:
            raise ValueError("Invalid saved audience")
        ref = audience_ref or secrets.token_urlsafe(12)
        with self._lock:
            self.payment_connection.execute(
                "INSERT INTO payment_audiences(ref,name,members_json) VALUES(?,?,?) "
                "ON CONFLICT(ref) DO UPDATE SET name=excluded.name,members_json=excluded.members_json,updated_at=CURRENT_TIMESTAMP",
                (ref, clean_name, json.dumps(members, separators=(",", ":"))),
            )
            self._payment_audit(
                "audience-saved", actor_user_id=actor_user_id, actor_platform=actor_platform,
                note=f"{clean_name}:{len(members)}",
            )
            self.payment_connection.commit()
        return next(item for item in self.saved_payment_audiences() if item["ref"] == ref)

    def create_payment_reminder_preview(
        self, offer_ref: str, platform: str, student_numbers: list[str], *, purpose: str = "reminder"
    ) -> dict:
        members = sorted(set(value for item in student_numbers if (value := normalize_student_number(item))))
        clean_purpose = purpose if purpose in {"reminder", "product-share"} else "reminder"
        digest = hashlib.sha256((clean_purpose + "|" + offer_ref + "|" + platform + "|" + "|".join(members)).encode("utf-8")).hexdigest()
        ref = secrets.token_urlsafe(14)
        with self._lock:
            recent = self.payment_connection.execute(
                "SELECT ref,status,created_at FROM payment_reminder_batches WHERE offer_ref=? AND platform=? "
                "AND recipient_hash=? AND created_at>=datetime('now','-1 day') AND status IN ('sending','sent') LIMIT 1",
                (offer_ref, platform, digest),
            ).fetchone()
            if recent:
                return {"ref": str(recent[0]), "status": str(recent[1]), "duplicate": True, "recipientCount": len(members)}
            self.payment_connection.execute(
                "INSERT INTO payment_reminder_batches(ref,offer_ref,platform,recipient_hash,recipient_count,status) "
                "VALUES(?,?,?,?,?,'preview')",
                (ref, offer_ref, platform, digest, len(members)),
            )
            self.payment_connection.commit()
        return {"ref": ref, "status": "preview", "duplicate": False, "recipientCount": len(members)}

    def finish_payment_reminder(self, ref: str, *, status: str, sent_count: int) -> None:
        if status not in {"sending", "sent", "failed", "canceled"}:
            raise ValueError("Invalid reminder status")
        with self._lock:
            self.payment_connection.execute(
                "UPDATE payment_reminder_batches SET status=?,sent_count=?,updated_at=CURRENT_TIMESTAMP WHERE ref=?",
                (status, max(0, int(sent_count)), ref),
            )
            self.payment_connection.commit()

    def payment_reminder(self, ref: str) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT ref,offer_ref,platform,recipient_count,status,sent_count,created_at,updated_at "
                "FROM payment_reminder_batches WHERE ref=?",
                (str(ref),),
            ).fetchone()
        if row is None:
            return None
        return {
            "ref": str(row[0]), "offerRef": str(row[1]), "platform": str(row[2]),
            "recipientCount": int(row[3]), "status": str(row[4]), "sentCount": int(row[5]),
            "createdAt": str(row[6]), "updatedAt": str(row[7]),
        }

    def record_payment_action(
        self,
        action: str,
        *,
        actor_user_id: int,
        actor_platform: str,
        offer_ref: str = "",
        note: str = "",
    ) -> None:
        with self._lock:
            self._payment_audit(
                action, actor_user_id=actor_user_id, actor_platform=actor_platform,
                offer_ref=offer_ref, note=note,
            )
            self.payment_connection.commit()

    def start_dialog(self, user_id: int, kind: str, step: str, payload: dict | None = None) -> dict:
        encoded = json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self.connection.execute(
                "INSERT INTO bot_dialogs(user_id,kind,step,payload_json) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET kind=excluded.kind,step=excluded.step,"
                "payload_json=excluded.payload_json,updated_at=CURRENT_TIMESTAMP",
                (user_id, kind, step, encoded),
            )
            self.connection.commit()
        return {"kind": kind, "step": step, "payload": dict(payload or {})}

    def dialog(self, user_id: int) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT kind,step,payload_json,updated_at FROM bot_dialogs "
                "WHERE user_id=? AND ("
                "(kind IN ('onboarding-v1','class-auth-v1') AND updated_at >= datetime('now','-1 day')) OR "
                "(kind NOT IN ('onboarding-v1','class-auth-v1') AND updated_at >= datetime('now','-30 minutes'))"
                ")",
                (user_id,),
            ).fetchone()
            if row is None and self.connection.execute(
                "SELECT 1 FROM bot_dialogs WHERE user_id=?", (user_id,)
            ).fetchone():
                self.connection.execute("DELETE FROM bot_dialogs WHERE user_id=?", (user_id,))
                self.connection.commit()
        if row is None:
            return None
        try:
            payload = json.loads(str(row[2]))
        except json.JSONDecodeError:
            payload = {}
        return {
            "kind": str(row[0]),
            "step": str(row[1]),
            "payload": payload if isinstance(payload, dict) else {},
            "updatedAt": str(row[3]),
        }

    def update_dialog(self, user_id: int, *, step: str, payload: dict) -> dict | None:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            cursor = self.connection.execute(
                "UPDATE bot_dialogs SET step=?,payload_json=?,updated_at=CURRENT_TIMESTAMP WHERE user_id=?",
                (step, encoded, user_id),
            )
            self.connection.commit()
        return self.dialog(user_id) if cursor.rowcount else None

    def clear_dialog(self, user_id: int) -> None:
        with self._lock:
            self.connection.execute("DELETE FROM bot_dialogs WHERE user_id=?", (user_id,))
            self.connection.commit()

    def button_mode(self, user_id: int) -> str:
        with self._lock:
            row = self.connection.execute(
                "SELECT button_mode FROM bot_ui_preferences WHERE user_id=?", (int(user_id),)
            ).fetchone()
        return "reply" if row and str(row[0]) == "reply" else "inline"

    def set_button_mode(self, user_id: int, mode: str) -> None:
        if mode not in {"inline", "reply"}:
            raise ValueError("Unknown button mode")
        with self._lock:
            self.connection.execute(
                "INSERT INTO bot_ui_preferences(user_id,button_mode) VALUES(?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET button_mode=excluded.button_mode,"
                "updated_at=CURRENT_TIMESTAMP",
                (int(user_id), mode),
            )
            if mode == "inline":
                self.connection.execute("DELETE FROM bot_reply_navigation WHERE user_id=?", (int(user_id),))
            self.connection.commit()

    def remember_reply_navigation(self, user_id: int, choices: dict[str, dict]) -> None:
        if len(choices) > 100 or any(len(key) > 80 for key in choices):
            raise ValueError("Too many reply navigation choices")
        encoded = json.dumps(choices, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self.connection.execute(
                "INSERT INTO bot_reply_navigation(user_id,choices_json) VALUES(?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET choices_json=excluded.choices_json,"
                "updated_at=CURRENT_TIMESTAMP",
                (int(user_id), encoded),
            )
            self.connection.commit()

    def clear_reply_navigation(self, user_id: int) -> None:
        with self._lock:
            self.connection.execute(
                "DELETE FROM bot_reply_navigation WHERE user_id=?", (int(user_id),)
            )
            self.connection.commit()

    def reply_navigation_choice(self, user_id: int, label: str) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT choices_json FROM bot_reply_navigation WHERE user_id=?", (int(user_id),)
            ).fetchone()
        if not row:
            return None
        try:
            choices = json.loads(str(row[0]))
        except (ValueError, TypeError):
            return None
        choice = choices.get(str(label)) if isinstance(choices, dict) else None
        return dict(choice) if isinstance(choice, dict) else None

    def mark_reply_keyboard_active(self, user_id: int) -> None:
        with self._lock:
            self.connection.execute(
                "INSERT INTO reply_keyboard_state(user_id,active,cleanup_version) VALUES(?,1,'') "
                "ON CONFLICT(user_id) DO UPDATE SET active=1,cleanup_version='',updated_at=CURRENT_TIMESTAMP",
                (int(user_id),),
            )
            self.connection.commit()

    def mark_reply_keyboard_removed(self, user_id: int, cleanup_version: str) -> None:
        if not cleanup_version:
            raise ValueError("Reply-keyboard cleanup version is required")
        with self._lock:
            self.connection.execute(
                "INSERT INTO reply_keyboard_state(user_id,active,cleanup_version) VALUES(?,0,?) "
                "ON CONFLICT(user_id) DO UPDATE SET active=0,cleanup_version=excluded.cleanup_version,"
                "updated_at=CURRENT_TIMESTAMP",
                (int(user_id), cleanup_version[:80]),
            )
            self.connection.commit()

    def reply_keyboard_needs_removal(self, user_id: int, cleanup_version: str) -> bool:
        with self._lock:
            row = self.connection.execute(
                "SELECT active,cleanup_version FROM reply_keyboard_state WHERE user_id=?",
                (int(user_id),),
            ).fetchone()
        return row is None or bool(int(row[0])) or str(row[1]) != cleanup_version

    def runtime_value(self, key: str) -> str:
        with self._lock:
            row = self.connection.execute("SELECT value FROM runtime_state WHERE key=?", (key,)).fetchone()
        return str(row[0]) if row else ""

    def runtime_values_with_prefix(self, prefix: str) -> dict[str, str]:
        """Fetch server-side pending workflow records without exposing other keys."""
        if not prefix or len(prefix) > 100 or any(ch in prefix for ch in "%_"):
            raise ValueError("Invalid runtime state prefix")
        with self._lock:
            rows = self.connection.execute(
                "SELECT key,value FROM runtime_state WHERE key LIKE ? ORDER BY key LIMIT 100",
                (prefix + "%",),
            ).fetchall()
        return {str(key): str(value) for key, value in rows}

    def remember_payment_link(self, order_token: str, user_id: int, url: str) -> None:
        """Keep the gateway address of a new order so it can be reopened for a while."""
        now = int(time.time())
        with self._lock:
            self.connection.execute("DELETE FROM payment_links WHERE created_at<?", (now - 86400,))
            self.connection.execute(
                "INSERT INTO payment_links(order_token,user_id,url,created_at) VALUES(?,?,?,?) "
                "ON CONFLICT(order_token) DO UPDATE SET user_id=excluded.user_id,url=excluded.url,"
                "created_at=excluded.created_at",
                (str(order_token), int(user_id), str(url)[:600], now),
            )
            self.connection.commit()

    def payment_link(self, order_token: str, user_id: int, *, max_age_seconds: int = 900) -> str:
        with self._lock:
            row = self.connection.execute(
                "SELECT url FROM payment_links WHERE order_token=? AND user_id=? AND created_at>=?",
                (str(order_token), int(user_id), int(time.time()) - int(max_age_seconds)),
            ).fetchone()
        return str(row[0]) if row else ""

    def set_runtime_value(self, key: str, value: str) -> None:
        with self._lock:
            self.connection.execute(
                "INSERT INTO runtime_state(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self.connection.commit()

    def protected_media_created_between(self, start_utc: str, end_utc: str) -> list[dict]:
        """Return active canonical source records first registered in the requested UTC window."""
        with self._lock:
            rows = self.connection.execute(
                "SELECT source_message_id,course_code,course_name,term,session_no,content_kind,created_at "
                "FROM protected_media_sources WHERE active=1 AND created_at>=? AND created_at<=? "
                "ORDER BY created_at,source_message_id,content_kind",
                (str(start_utc), str(end_utc)),
            ).fetchall()
        return [
            {
                "sourceMessageId": int(row[0]),
                "courseCode": str(row[1]),
                "courseName": str(row[2]),
                "term": int(row[3]),
                "sessionNo": int(row[4]),
                "contentKind": str(row[5]),
                "createdAt": str(row[6]),
            }
            for row in rows
        ]

    def latest_daily_content_digest_cutoff(self) -> str:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT window_end FROM daily_content_digests ORDER BY window_end DESC LIMIT 1"
            ).fetchone()
        return str(row[0]) if row else ""

    def daily_content_digest(self, digest_date: str) -> dict | None:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT payload_json,window_start,window_end,source_count FROM daily_content_digests "
                "WHERE digest_date=?",
                (str(digest_date),),
            ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(str(row[0]))
        except json.JSONDecodeError:
            return None
        if not isinstance(payload, dict):
            return None
        payload.setdefault("windowStart", str(row[1]))
        payload.setdefault("windowEnd", str(row[2]))
        payload.setdefault("sourceCount", int(row[3]))
        return payload

    def create_daily_content_digest(
        self,
        digest_date: str,
        *,
        payload: dict,
        window_start: str,
        window_end: str,
    ) -> dict:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self.payment_connection.execute(
                "INSERT OR IGNORE INTO daily_content_digests("
                "digest_date,payload_json,window_start,window_end,source_count"
                ") VALUES(?,?,?,?,?)",
                (str(digest_date), encoded, str(window_start), str(window_end), len(payload.get("items", []))),
            )
            self.payment_connection.commit()
        current = self.daily_content_digest(digest_date)
        if current is None:
            raise RuntimeError("Daily content digest could not be persisted")
        return current

    def daily_content_digest_delivery_sent(self, digest_date: str, platform: str, platform_user_id: int) -> bool:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT status FROM daily_content_digest_deliveries "
                "WHERE digest_date=? AND platform=? AND platform_user_id=?",
                (str(digest_date), str(platform), int(platform_user_id)),
            ).fetchone()
        return bool(row and str(row[0]) == "sent")

    def daily_content_digest_attempts(self, digest_date: str, platform: str, platform_user_id: int) -> int:
        with self._lock:
            row = self.payment_connection.execute(
                "SELECT attempts FROM daily_content_digest_deliveries "
                "WHERE digest_date=? AND platform=? AND platform_user_id=?",
                (str(digest_date), str(platform), int(platform_user_id)),
            ).fetchone()
        return int(row[0] or 0) if row else 0

    def record_daily_content_digest_delivery(
        self,
        digest_date: str,
        platform: str,
        platform_user_id: int,
        *,
        sent: bool,
        error: str = "",
    ) -> None:
        status = "sent" if sent else "failed"
        with self._lock:
            self.payment_connection.execute(
                "INSERT INTO daily_content_digest_deliveries("
                "digest_date,platform,platform_user_id,status,attempts,last_error,sent_at"
                ") VALUES(?,?,?,?,1,?,CASE WHEN ?='sent' THEN CURRENT_TIMESTAMP ELSE '' END) "
                "ON CONFLICT(digest_date,platform,platform_user_id) DO UPDATE SET "
                "status=excluded.status,attempts=daily_content_digest_deliveries.attempts+1,"
                "last_error=excluded.last_error,"
                "sent_at=CASE WHEN excluded.status='sent' THEN CURRENT_TIMESTAMP "
                "ELSE daily_content_digest_deliveries.sent_at END,"
                "updated_at=CURRENT_TIMESTAMP",
                (
                    str(digest_date), str(platform), int(platform_user_id), status,
                    str(error)[:160], status,
                ),
            )
            self.payment_connection.commit()

    @staticmethod
    def _protected_media_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        return {
            "id": int(row[0]),
            "sourceChatId": int(row[1]),
            "sourceMessageId": int(row[2]),
            "courseCode": str(row[3]),
            "courseName": str(row[4]),
            "courseTag": str(row[5]),
            "term": int(row[6]),
            "sessionNo": int(row[7]),
            "contentKind": str(row[8]),
            "telegramMethod": str(row[9]),
            "fileId": str(row[10]),
            "fileUniqueId": str(row[11]),
            "fileName": str(row[12]),
            "mimeType": str(row[13]),
            "caption": str(row[14]),
        }

    def replace_protected_media_message(
        self,
        source_chat_id: int,
        source_message_id: int,
        records: list[dict],
    ) -> int:
        """Atomically replace caption-derived routes without storing file bytes."""
        if source_chat_id >= 0 or source_message_id <= 0:
            raise ValueError("Invalid Telegram source message")
        active_kinds = {str(item.get("contentKind") or "") for item in records}
        if not active_kinds <= {"voice", "power", "booklet", "reference", "ai_booklet", "dentnote", "flashcard", "fast_review"}:
            # Refused before anything is switched off.
            raise ValueError("Invalid protected media kind")
        with self._lock:
            previous_file_ids = self._sold_route_file_ids(source_chat_id, source_message_id)
            self.connection.execute(
                "UPDATE protected_media_sources SET active=0,updated_at=CURRENT_TIMESTAMP "
                "WHERE source_chat_id=? AND source_message_id=?",
                (source_chat_id, source_message_id),
            )
            for item in records:
                kind = str(item.get("contentKind") or "")
                self.connection.execute(
                    "INSERT INTO protected_media_sources("
                    "source_chat_id,source_message_id,course_code,course_name,course_tag,term,session_no,"
                    "content_kind,telegram_method,file_id,file_unique_id,file_name,mime_type,caption,active"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1) "
                    "ON CONFLICT(source_chat_id,source_message_id,content_kind,course_code,session_no) DO UPDATE SET "
                    "course_code=excluded.course_code,course_name=excluded.course_name,"
                    "course_tag=excluded.course_tag,term=excluded.term,session_no=excluded.session_no,"
                    "telegram_method=excluded.telegram_method,"
                    "file_id=CASE WHEN excluded.file_id!='' THEN excluded.file_id ELSE protected_media_sources.file_id END,"
                    "file_unique_id=CASE WHEN excluded.file_unique_id!='' THEN excluded.file_unique_id ELSE protected_media_sources.file_unique_id END,"
                    "file_name=CASE WHEN excluded.file_name!='' THEN excluded.file_name ELSE protected_media_sources.file_name END,"
                    "mime_type=excluded.mime_type,caption=excluded.caption,active=1,updated_at=CURRENT_TIMESTAMP",
                    (
                        source_chat_id, source_message_id, str(item.get("courseCode") or "")[:80],
                        str(item.get("courseName") or "")[:160], str(item.get("courseTag") or "")[:80],
                        int(item.get("term") or 0), int(item.get("sessionNo") or 0), kind,
                        str(item.get("telegramMethod") or ""), str(item.get("fileId") or "")[:300],
                        str(item.get("fileUniqueId") or "")[:200], str(item.get("fileName") or "")[:240],
                        str(item.get("mimeType") or "")[:120], str(item.get("caption") or "")[:3000],
                    ),
                )
            if active_kinds:
                placeholders = ",".join("?" for _ in active_kinds)
                self.connection.execute(
                    f"UPDATE protected_media_sources SET active=0,updated_at=CURRENT_TIMESTAMP "
                    f"WHERE source_chat_id=? AND source_message_id=? AND content_kind NOT IN ({placeholders})",
                    (source_chat_id, source_message_id, *sorted(active_kinds)),
                )
            self.connection.commit()
            self._follow_replaced_sold_file(source_chat_id, source_message_id, previous_file_ids)
        return len(records)

    def _sold_route_file_ids(self, source_chat_id: int, source_message_id: int) -> set[str]:
        """Telegram identities the separately sold routes of one channel post have now."""
        return {
            str(row[0])
            for row in self.connection.execute(
                "SELECT DISTINCT file_unique_id FROM protected_media_sources WHERE source_chat_id=? "
                "AND source_message_id=? AND content_kind IN ('dentnote','flashcard','fast_review') "
                "AND file_unique_id!=''",
                (int(source_chat_id), int(source_message_id)),
            )
        }

    def _follow_replaced_sold_file(
        self, source_chat_id: int, source_message_id: int, previous_file_ids: set[str],
    ) -> int:
        """Keep a sale attached to its channel post when the post's file is replaced.

        Replacing or renaming a file in Telegram gives it a new file_unique_id.
        The sale is matched by that id, so without this its course button would
        disappear while the product is still on sale. Call with the lock held.
        """
        current = self.connection.execute(
            "SELECT DISTINCT file_id,file_unique_id FROM protected_media_sources WHERE source_chat_id=? "
            "AND source_message_id=? AND active=1 AND telegram_method='sendDocument' "
            "AND content_kind IN ('dentnote','flashcard','fast_review') "
            "AND file_id!='' AND file_unique_id!=''",
            (int(source_chat_id), int(source_message_id)),
        ).fetchall()
        if len(current) != 1:
            return 0
        file_id, file_unique_id = str(current[0][0]), str(current[0][1])
        previous = sorted(previous_file_ids - {file_unique_id})
        same_file = f" OR file_unique_id IN ({','.join('?' for _ in previous)})" if previous else ""
        cursor = self.payment_connection.execute(
            "UPDATE paid_file_assets SET file_id=?,file_unique_id=?,updated_at=CURRENT_TIMESTAMP "
            "WHERE active=1 AND telegram_method='sendDocument' AND file_unique_id!=? "
            f"AND ((source_chat_id=? AND source_message_id=?){same_file})",
            (file_id, file_unique_id, file_unique_id, int(source_chat_id), int(source_message_id), *previous),
        )
        self.payment_connection.commit()
        return int(cursor.rowcount)

    def deactivate_missing_protected_media_messages(
        self,
        source_chat_id: int,
        live_message_ids: list[int] | tuple[int, ...] | set[int],
    ) -> int:
        """Deactivate routes whose source messages no longer exist in a fully scanned channel."""
        if source_chat_id >= 0:
            raise ValueError("Invalid Telegram source channel")
        message_ids = sorted({int(value) for value in live_message_ids if int(value) > 0})
        with self._lock:
            if message_ids:
                placeholders = ",".join("?" for _ in message_ids)
                cursor = self.connection.execute(
                    f"UPDATE protected_media_sources SET active=0,updated_at=CURRENT_TIMESTAMP "
                    f"WHERE source_chat_id=? AND active=1 AND source_message_id NOT IN ({placeholders})",
                    (source_chat_id, *message_ids),
                )
            else:
                cursor = self.connection.execute(
                    "UPDATE protected_media_sources SET active=0,updated_at=CURRENT_TIMESTAMP "
                    "WHERE source_chat_id=? AND active=1",
                    (source_chat_id,),
                )
            self.connection.commit()
            return int(cursor.rowcount)

    def update_protected_media_file(
        self,
        source_chat_id: int,
        source_message_id: int,
        *,
        file_id: str,
        file_unique_id: str = "",
        file_name: str = "",
        mime_type: str = "",
    ) -> int:
        """Hydrate Bot API file metadata for an already registered source message."""
        if source_chat_id >= 0 or source_message_id <= 0 or not str(file_id).strip():
            raise ValueError("Invalid protected media file metadata")
        with self._lock:
            previous_file_ids = self._sold_route_file_ids(source_chat_id, source_message_id)
            cursor = self.connection.execute(
                "UPDATE protected_media_sources SET file_id=?,file_unique_id=?,"
                "file_name=CASE WHEN ?!='' THEN ? ELSE file_name END,"
                "mime_type=CASE WHEN ?!='' THEN ? ELSE mime_type END,updated_at=CURRENT_TIMESTAMP "
                "WHERE source_chat_id=? AND source_message_id=? AND active=1",
                (
                    str(file_id)[:300], str(file_unique_id)[:200],
                    str(file_name)[:240], str(file_name)[:240],
                    str(mime_type)[:120], str(mime_type)[:120],
                    source_chat_id, source_message_id,
                ),
            )
            self.connection.commit()
            self._follow_replaced_sold_file(source_chat_id, source_message_id, previous_file_ids)
            return int(cursor.rowcount)

    def protected_media_for(
        self,
        *,
        course_code: str,
        term: int,
        session_no: int,
        content_kind: str,
    ) -> list[dict]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT id,source_chat_id,source_message_id,course_code,course_name,course_tag,term,"
                "session_no,content_kind,telegram_method,file_id,file_unique_id,file_name,mime_type,caption "
                "FROM protected_media_sources WHERE course_code=? AND term=? AND session_no=? "
                "AND content_kind=? AND active=1 ORDER BY source_message_id",
                (course_code, term, session_no, content_kind),
            ).fetchall()
        return [dict(payload) for row in rows if (payload := self._protected_media_payload(row)) is not None]

    def protected_media_for_tag(
        self,
        *,
        course_tag: str,
        term: int,
        session_no: int,
        content_kind: str,
    ) -> list[dict]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT id,source_chat_id,source_message_id,course_code,course_name,course_tag,term,"
                "session_no,content_kind,telegram_method,file_id,file_unique_id,file_name,mime_type,caption "
                "FROM protected_media_sources WHERE course_tag=? AND term=? AND session_no=? "
                "AND content_kind=? AND active=1 ORDER BY source_message_id",
                (str(course_tag), int(term), int(session_no), str(content_kind)),
            ).fetchall()
        return [dict(payload) for row in rows if (payload := self._protected_media_payload(row)) is not None]

    def protected_media_counts_for_tag(
        self,
        *,
        course_tag: str,
        term: int,
        session_no: int,
    ) -> dict[str, int]:
        """Return the live active-content counts for one canonical lesson."""
        with self._lock:
            rows = self.connection.execute(
                "SELECT content_kind,COUNT(*) FROM protected_media_sources "
                "WHERE course_tag=? AND term=? AND session_no=? AND active=1 "
                "GROUP BY content_kind",
                (str(course_tag), int(term), int(session_no)),
            ).fetchall()
        return {
            str(row[0]): max(0, int(row[1] or 0))
            for row in rows
            if str(row[0]) in {"voice", "power", "booklet", "reference", "ai_booklet", "dentnote", "flashcard", "fast_review"}
        }

    def protected_media_session_counts_for_tag(
        self,
        *,
        course_tag: str,
        term: int,
        content_kind: str,
    ) -> dict[int, int]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT session_no,COUNT(*) FROM protected_media_sources "
                "WHERE course_tag=? AND term=? AND content_kind=? AND active=1 "
                "GROUP BY session_no ORDER BY session_no",
                (str(course_tag), int(term), str(content_kind)),
            ).fetchall()
        return {
            int(row[0]): max(0, int(row[1] or 0))
            for row in rows
            if 1 <= int(row[0]) <= 40
        }

    def protected_media_source(self, source_id: int) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT id,source_chat_id,source_message_id,course_code,course_name,course_tag,term,"
                "session_no,content_kind,telegram_method,file_id,file_unique_id,file_name,mime_type,caption "
                "FROM protected_media_sources WHERE id=? AND active=1",
                (source_id,),
            ).fetchone()
        return self._protected_media_payload(row)

    def cache_personalized_media_file(
        self,
        user_id: int,
        source_id: int,
        file_id: str,
        *,
        file_unique_id: str = "",
    ) -> None:
        if user_id <= 0 or source_id <= 0 or not file_id:
            raise ValueError("Invalid personalized media cache entry")
        with self._lock:
            self.connection.execute(
                "INSERT INTO personalized_media_cache(user_id,source_id,file_id,file_unique_id) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id,source_id) DO UPDATE SET file_id=excluded.file_id,"
                "file_unique_id=excluded.file_unique_id,created_at=CURRENT_TIMESTAMP",
                (user_id, source_id, file_id[:300], file_unique_id[:200]),
            )
            self.connection.commit()

    def personalized_media_file(self, user_id: int, source_id: int) -> str:
        with self._lock:
            row = self.connection.execute(
                "SELECT file_id FROM personalized_media_cache WHERE user_id=? AND source_id=?",
                (user_id, source_id),
            ).fetchone()
        return str(row[0]) if row else ""

    @staticmethod
    def _booklet_issuance_payload(row: tuple | None) -> dict | None:
        if row is None:
            return None
        return {
            "issuanceId": str(row[0]),
            "userId": int(row[1]),
            "sourceId": int(row[2]),
            "documentId": str(row[3]),
            "traceCode": str(row[4]),
            "fingerprintHash": str(row[5]),
            "watermarkVersion": str(row[6]),
            "sourceHash": str(row[7]),
            "status": str(row[8]),
            "issuedAt": str(row[9]),
            "telegramFileId": str(row[10]),
            "telegramFileUniqueId": str(row[11]),
        }

    def sent_booklet_issuance(
        self,
        user_id: int,
        source_id: int,
        document_id: str,
        watermark_version: str,
    ) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT issuance_id,user_id,source_id,document_id,trace_code,fingerprint_hash,"
                "watermark_version,source_hash,status,issued_at,telegram_file_id,telegram_file_unique_id "
                "FROM booklet_issuances WHERE user_id=? AND document_id=? "
                "AND watermark_version=? AND status='sent' AND telegram_file_id!='' "
                "ORDER BY updated_at DESC LIMIT 1",
                (int(user_id), str(document_id), str(watermark_version)),
            ).fetchone()
        return self._booklet_issuance_payload(row)

    def booklet_issuance_for_source_hash(
        self,
        user_id: int,
        source_id: int,
        document_id: str,
        source_hash: str,
        watermark_version: str,
    ) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT issuance_id,user_id,source_id,document_id,trace_code,fingerprint_hash,"
                "watermark_version,source_hash,status,issued_at,telegram_file_id,telegram_file_unique_id "
                "FROM booklet_issuances WHERE user_id=? AND document_id=? "
                "AND source_hash=? AND watermark_version=? LIMIT 1",
                (int(user_id), str(document_id), str(source_hash), str(watermark_version)),
            ).fetchone()
        return self._booklet_issuance_payload(row)

    def create_booklet_issuance(
        self,
        *,
        issuance_id: str,
        user_id: int,
        source_id: int,
        document_id: str,
        trace_code: str,
        fingerprint_hash: str,
        watermark_version: str,
        source_hash: str,
    ) -> dict:
        values = (
            str(issuance_id), int(user_id), int(source_id), str(document_id)[:240],
            str(trace_code)[:32], str(fingerprint_hash)[:64], str(watermark_version)[:80],
            str(source_hash)[:64],
        )
        if values[1] <= 0 or values[2] <= 0 or len(values[5]) != 64 or len(values[7]) != 64:
            raise ValueError("Invalid booklet issuance")
        with self._lock:
            self.connection.execute(
                "INSERT OR IGNORE INTO booklet_issuances(issuance_id,user_id,source_id,document_id,trace_code,"
                "fingerprint_hash,watermark_version,source_hash,status) VALUES(?,?,?,?,?,?,?,?, 'queued')",
                values,
            )
            self.connection.commit()
        result = self.booklet_issuance_for_source_hash(
            user_id, source_id, document_id, source_hash, watermark_version
        )
        if result is None:
            raise RuntimeError("Booklet issuance was not persisted")
        return result

    def mark_booklet_issuance_processing(self, issuance_id: str) -> bool:
        with self._lock:
            cursor = self.connection.execute(
                "UPDATE booklet_issuances SET status='processing',updated_at=CURRENT_TIMESTAMP "
                "WHERE issuance_id=? AND status IN ('queued','failed')",
                (str(issuance_id),),
            )
            self.connection.commit()
            return bool(cursor.rowcount)

    def mark_booklet_issuance_sent(
        self,
        issuance_id: str,
        *,
        telegram_file_id: str,
        telegram_file_unique_id: str = "",
    ) -> None:
        if not telegram_file_id:
            raise ValueError("Telegram file ID is required")
        with self._lock:
            self.connection.execute(
                "UPDATE booklet_issuances SET status='sent',telegram_file_id=?,telegram_file_unique_id=?,"
                "issued_at=CURRENT_TIMESTAMP,updated_at=CURRENT_TIMESTAMP WHERE issuance_id=?",
                (str(telegram_file_id)[:300], str(telegram_file_unique_id)[:200], str(issuance_id)),
            )
            self.connection.commit()

    def complete_booklet_issuance(
        self,
        issuance_id: str,
        *,
        telegram_file_id: str,
        telegram_file_unique_id: str = "",
    ) -> None:
        """Atomically publish a reusable Telegram file and its source cache."""
        if not telegram_file_id:
            raise ValueError("Telegram file ID is required")
        with self._lock:
            try:
                self.connection.execute("BEGIN IMMEDIATE")
                row = self.connection.execute(
                    "SELECT user_id,source_id FROM booklet_issuances WHERE issuance_id=?",
                    (str(issuance_id),),
                ).fetchone()
                if row is None:
                    raise ValueError("Booklet issuance does not exist")
                self.connection.execute(
                    "UPDATE booklet_issuances SET status='sent',telegram_file_id=?,telegram_file_unique_id=?,"
                    "issued_at=CURRENT_TIMESTAMP,updated_at=CURRENT_TIMESTAMP WHERE issuance_id=?",
                    (
                        str(telegram_file_id)[:300], str(telegram_file_unique_id)[:200],
                        str(issuance_id),
                    ),
                )
                self.connection.execute(
                    "INSERT INTO personalized_media_cache(user_id,source_id,file_id,file_unique_id) "
                    "VALUES(?,?,?,?) ON CONFLICT(user_id,source_id) DO UPDATE SET "
                    "file_id=excluded.file_id,file_unique_id=excluded.file_unique_id,"
                    "created_at=CURRENT_TIMESTAMP",
                    (
                        int(row[0]), int(row[1]), str(telegram_file_id)[:300],
                        str(telegram_file_unique_id)[:200],
                    ),
                )
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise

    def invalidate_booklet_issuance_file(self, issuance_id: str) -> None:
        """Forget only an explicitly rejected Telegram file_id, retaining attribution."""
        with self._lock:
            try:
                self.connection.execute("BEGIN IMMEDIATE")
                row = self.connection.execute(
                    "SELECT user_id,source_id FROM booklet_issuances WHERE issuance_id=?",
                    (str(issuance_id),),
                ).fetchone()
                self.connection.execute(
                    "UPDATE booklet_issuances SET status='failed',telegram_file_id='',"
                    "telegram_file_unique_id='',updated_at=CURRENT_TIMESTAMP WHERE issuance_id=?",
                    (str(issuance_id),),
                )
                if row is not None:
                    self.connection.execute(
                        "DELETE FROM personalized_media_cache WHERE user_id=? AND source_id=?",
                        (int(row[0]), int(row[1])),
                    )
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise

    def recover_stale_booklet_issuances(self, max_age_seconds: int) -> int:
        modifier = f"-{max(60, int(max_age_seconds))} seconds"
        with self._lock:
            cursor = self.connection.execute(
                "UPDATE booklet_issuances SET status='failed',updated_at=CURRENT_TIMESTAMP "
                "WHERE status='processing' AND updated_at < datetime('now', ?)",
                (modifier,),
            )
            self.connection.commit()
            return int(cursor.rowcount)

    def claim_booklet_request(
        self,
        user_id: int,
        document_id: str,
        *,
        now_epoch: int,
        window_seconds: int,
        max_requests: int,
        cooldown_seconds: int,
    ) -> str:
        """Durable rate limit used before a request consumes queue capacity."""
        user_id = int(user_id)
        document_id = str(document_id)[:240]
        if user_id <= 0 or not document_id:
            return "invalid"
        cutoff = int(now_epoch) - max(1, int(window_seconds))
        with self._lock:
            try:
                self.connection.execute("BEGIN IMMEDIATE")
                self.connection.execute(
                    "DELETE FROM booklet_request_events WHERE requested_at < ?",
                    (cutoff,),
                )
                recent_same = self.connection.execute(
                    "SELECT MAX(requested_at) FROM booklet_request_events "
                    "WHERE user_id=? AND document_id=?",
                    (user_id, document_id),
                ).fetchone()
                if recent_same and recent_same[0] is not None and int(now_epoch) - int(recent_same[0]) < int(cooldown_seconds):
                    self.connection.rollback()
                    return "cooldown"
                count = int(self.connection.execute(
                    "SELECT COUNT(*) FROM booklet_request_events WHERE user_id=? AND requested_at>=?",
                    (user_id, cutoff),
                ).fetchone()[0])
                if count >= max(1, int(max_requests)):
                    self.connection.rollback()
                    return "rate-limited"
                self.connection.execute(
                    "INSERT INTO booklet_request_events(user_id,document_id,requested_at) VALUES(?,?,?)",
                    (user_id, document_id, int(now_epoch)),
                )
                self.connection.commit()
                return "claimed"
            except Exception:
                self.connection.rollback()
                raise

    def mark_booklet_issuance_failed(self, issuance_id: str) -> None:
        with self._lock:
            self.connection.execute(
                "UPDATE booklet_issuances SET status='failed',updated_at=CURRENT_TIMESTAMP WHERE issuance_id=?",
                (str(issuance_id),),
            )
            self.connection.commit()

    def forensic_booklet_candidates(
        self,
        *,
        trace_code: str = "",
        document_id: str = "",
        source_hash: str = "",
        watermark_version: str = "",
        limit: int = 5000,
    ) -> list[dict]:
        clauses = ["status='sent'"]
        values: list[object] = []
        if trace_code:
            clauses.append("trace_code=?")
            values.append(str(trace_code))
        if document_id:
            clauses.append("document_id=?")
            values.append(str(document_id))
        if source_hash:
            clauses.append("source_hash=?")
            values.append(str(source_hash))
        if watermark_version:
            clauses.append("watermark_version=?")
            values.append(str(watermark_version))
        values.append(max(1, min(int(limit), 5000)))
        with self._lock:
            rows = self.connection.execute(
                "SELECT issuance_id,user_id,source_id,document_id,trace_code,fingerprint_hash,"
                "watermark_version,source_hash,status,issued_at,telegram_file_id,telegram_file_unique_id "
                "FROM booklet_issuances WHERE " + " AND ".join(clauses) + " ORDER BY issued_at DESC LIMIT ?",
                tuple(values),
            ).fetchall()
        return [dict(payload) for row in rows if (payload := self._booklet_issuance_payload(row)) is not None]

    def record_protected_media_delivery(
        self,
        user_id: int,
        source_id: int,
        status: str,
        *,
        message_id: int = 0,
        source_type: str = "booklet",
    ) -> None:
        if status not in {"sent", "failed", "denied"}:
            raise ValueError("Invalid delivery status")
        with self._lock:
            self.connection.execute(
                "INSERT INTO protected_media_deliveries(user_id,source_id,status,message_id,source_type) "
                "VALUES(?,?,?,?,?)",
                (user_id, source_id, status, max(0, int(message_id)), str(source_type or "booklet")),
            )
            self.connection.commit()

    def protected_media_failure_count(self, user_id: int, source_id: int, *, source_type: str = "booklet") -> int:
        """Failures since the last confirmed delivery of this exact file."""
        with self._lock:
            row = self.connection.execute(
                "SELECT COUNT(*) FROM protected_media_deliveries "
                "WHERE user_id=:user AND source_id=:source AND source_type=:kind AND status='failed' AND id>COALESCE(("
                "SELECT MAX(id) FROM protected_media_deliveries "
                "WHERE user_id=:user AND source_id=:source AND source_type=:kind AND status='sent'),0)",
                {"user": int(user_id), "source": int(source_id), "kind": str(source_type)},
            ).fetchone()
        return int(row[0] or 0)

    def latest_protected_media_delivery(
        self, user_id: int, source_id: int, *, source_type: str = ""
    ) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT status,message_id,created_at FROM protected_media_deliveries "
                "WHERE user_id=? AND source_id=? AND (?='' OR source_type=?) ORDER BY id DESC LIMIT 1",
                (int(user_id), int(source_id), str(source_type), str(source_type)),
            ).fetchone()
        if row is None:
            return None
        return {
            "status": str(row[0]),
            "messageIdPresent": int(row[1] or 0) > 0,
            "createdAtPresent": bool(str(row[2] or "")),
        }

    def failed_protected_media_candidates(self, *, limit: int = 20) -> list[tuple[int, int, str]]:
        """Unfulfilled requests due for bounded, idempotent delivery retry.

        Returns (user, source, source type). Excludes any user/file ever
        confirmed sent. Only active sources, recent failures, and
        backoff-expired attempts are eligible.
        """
        with self._lock:
            rows = self.connection.execute(
                "WITH attempts AS ("
                " SELECT user_id,source_id,source_type,MAX(id) latest_id,"
                " SUM(CASE WHEN status='sent' THEN 1 ELSE 0 END) sent_count,"
                " SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) failures"
                " FROM protected_media_deliveries WHERE source_type IN ('booklet','paid_file')"
                " GROUP BY user_id,source_id,source_type)"
                " SELECT d.user_id,d.source_id,d.source_type FROM attempts a"
                " JOIN protected_media_deliveries d ON d.id=a.latest_id"
                " LEFT JOIN protected_media_sources s ON d.source_type='booklet' AND s.id=d.source_id AND s.active=1"
                f" WHERE d.status='failed' AND a.sent_count=0 AND a.failures<{MAX_DELIVERY_ATTEMPTS}"
                " AND (d.source_type='paid_file' OR s.id IS NOT NULL)"
                " AND d.created_at>=datetime('now','-30 days')"
                " AND strftime('%s','now')-strftime('%s',d.created_at)"
                " >= min(3600,60*(1 << min(a.failures,6)))"
                " ORDER BY CASE WHEN d.source_type='paid_file' OR s.content_kind='ai_booklet' THEN 0 ELSE 1 END,"
                " d.created_at ASC LIMIT ?",
                (max(1, min(int(limit), 100)),),
            ).fetchall()
        return [(int(user_id), int(source_id), str(kind)) for user_id, source_id, kind in rows]

    def set_navid_challenge(self, daily_date: str, message_id: int, expires_at: str) -> None:
        with self._lock:
            self.connection.execute(
                "INSERT INTO navid_captcha_challenge(singleton,daily_date,message_id,expires_at) VALUES(1,?,?,?) "
                "ON CONFLICT(singleton) DO UPDATE SET daily_date=excluded.daily_date,message_id=excluded.message_id,"
                "expires_at=excluded.expires_at,created_at=CURRENT_TIMESTAMP",
                (daily_date, message_id, expires_at),
            )
            self.connection.commit()

    def navid_challenge(self) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT daily_date,message_id,expires_at FROM navid_captcha_challenge WHERE singleton=1"
            ).fetchone()
        return {"date": str(row[0]), "message_id": int(row[1]), "expires_at": str(row[2])} if row else None

    def clear_navid_challenge(self) -> None:
        with self._lock:
            self.connection.execute("DELETE FROM navid_captcha_challenge WHERE singleton=1")
            self.connection.commit()

    def set_hamiad_challenge(self, challenge_ref: str, message_id: int, expires_at: str) -> None:
        if not challenge_ref or message_id <= 0 or not expires_at:
            raise ValueError("Invalid Hamiad challenge binding")
        with self._lock:
            self.connection.execute(
                "INSERT INTO hamiad_captcha_challenge(singleton,challenge_ref,message_id,expires_at) "
                "VALUES(1,?,?,?) ON CONFLICT(singleton) DO UPDATE SET "
                "challenge_ref=excluded.challenge_ref,message_id=excluded.message_id,"
                "expires_at=excluded.expires_at,created_at=CURRENT_TIMESTAMP",
                (challenge_ref, message_id, expires_at),
            )
            self.connection.commit()

    def hamiad_challenge(self) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT challenge_ref,message_id,expires_at FROM hamiad_captcha_challenge WHERE singleton=1"
            ).fetchone()
        return {"challenge_ref": str(row[0]), "message_id": int(row[1]),
                "expires_at": str(row[2])} if row else None

    def take_hamiad_challenge(self, *, message_id: int) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT challenge_ref,message_id,expires_at FROM hamiad_captcha_challenge "
                "WHERE singleton=1 AND message_id=?", (message_id,)
            ).fetchone()
            if row:
                self.connection.execute(
                    "DELETE FROM hamiad_captcha_challenge WHERE singleton=1 AND message_id=?",
                    (message_id,)
                )
                self.connection.commit()
        return {"challenge_ref": str(row[0]), "message_id": int(row[1]),
                "expires_at": str(row[2])} if row else None

    def clear_hamiad_challenge(self) -> None:
        with self._lock:
            self.connection.execute("DELETE FROM hamiad_captcha_challenge WHERE singleton=1")
            self.connection.commit()

    def set_integration_challenge(
        self,
        user_id: int,
        *,
        challenge_ref: str,
        job_ref: str,
        connector: str,
        message_id: int,
        expires_at: str,
    ) -> None:
        if user_id <= 0 or message_id <= 0:
            raise ValueError("Invalid integration challenge binding")
        with self._lock:
            self.connection.execute(
                "INSERT INTO integration_captcha_challenges("
                "user_id,challenge_ref,job_ref,connector,message_id,expires_at"
                ") VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET "
                "challenge_ref=excluded.challenge_ref,job_ref=excluded.job_ref,"
                "connector=excluded.connector,message_id=excluded.message_id,"
                "expires_at=excluded.expires_at,created_at=CURRENT_TIMESTAMP",
                (user_id, challenge_ref, job_ref, connector, message_id, expires_at),
            )
            self.connection.commit()

    def integration_challenge(self, user_id: int) -> dict | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT challenge_ref,job_ref,connector,message_id,expires_at "
                "FROM integration_captcha_challenges WHERE user_id=?",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "challenge_ref": str(row[0]),
            "job_ref": str(row[1]),
            "connector": str(row[2]),
            "message_id": int(row[3]),
            "expires_at": str(row[4]),
        }

    def take_integration_challenge(self, user_id: int, *, message_id: int) -> dict | None:
        """Atomically consume the exact reply binding without storing its answer."""
        with self._lock:
            row = self.connection.execute(
                "SELECT challenge_ref,job_ref,connector,message_id,expires_at "
                "FROM integration_captcha_challenges WHERE user_id=? AND message_id=?",
                (user_id, message_id),
            ).fetchone()
            if row is not None:
                self.connection.execute(
                    "DELETE FROM integration_captcha_challenges WHERE user_id=? AND message_id=?",
                    (user_id, message_id),
                )
                self.connection.commit()
        if row is None:
            return None
        return {
            "challenge_ref": str(row[0]),
            "job_ref": str(row[1]),
            "connector": str(row[2]),
            "message_id": int(row[3]),
            "expires_at": str(row[4]),
        }

    def clear_integration_challenge(self, user_id: int) -> None:
        with self._lock:
            self.connection.execute("DELETE FROM integration_captcha_challenges WHERE user_id=?", (user_id,))
            self.connection.commit()

    def offset(self) -> int:
        with self._lock:
            row = self.connection.execute("SELECT value FROM runtime_state WHERE key='update_offset'").fetchone()
        return int(row[0]) if row else 0

    def save_offset(self, offset: int) -> None:
        with self._lock:
            self.connection.execute(
                "INSERT INTO runtime_state(key,value) VALUES('update_offset',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(offset),),
            )
            self.connection.commit()

    def known_private_bot_users(self) -> list[int]:
        """Known private chat users, including early onboarding visitors."""
        with self._lock:
            rows = self.connection.execute(
                "SELECT telegram_user_id FROM bot_users WHERE telegram_user_id>0 "
                "UNION SELECT user_id FROM reply_keyboard_state WHERE user_id>0 "
                "UNION SELECT user_id FROM bot_dialogs WHERE user_id>0 "
                "ORDER BY 1"
            ).fetchall()
        return [int(row[0]) for row in rows]

    def touch_user(self, user_id: int, section: str = "home") -> None:
        with self._lock:
            self.connection.execute(
                "INSERT INTO bot_users(telegram_user_id,last_section) VALUES(?,?) "
                "ON CONFLICT(telegram_user_id) DO UPDATE SET "
                "last_seen_at=CURRENT_TIMESTAMP,last_section=excluded.last_section",
                (user_id, section),
            )
            self.connection.commit()

    def remember_notification(self, notification_id: str) -> str:
        import hashlib

        ref = hashlib.sha256(notification_id.encode("utf-8")).hexdigest()[:16]
        with self._lock:
            self.connection.execute(
                "INSERT INTO notification_refs(ref,notification_id) VALUES(?,?) "
                "ON CONFLICT(ref) DO UPDATE SET notification_id=excluded.notification_id,updated_at=CURRENT_TIMESTAMP",
                (ref, notification_id),
            )
            self.connection.commit()
        return ref

    def remember_notifications(self, notification_ids: list[str]) -> list[str]:
        """Same refs as remember_notification(), in one transaction and only for new ids."""
        import hashlib

        pairs = [
            (hashlib.sha256(value.encode("utf-8")).hexdigest()[:16], value)
            for value in (str(item or "") for item in notification_ids)
        ]
        with self._lock:
            missing = [
                pair for pair in pairs
                if self.connection.execute(
                    "SELECT 1 FROM notification_refs WHERE ref=? AND notification_id=?", pair
                ).fetchone() is None
            ]
            if missing:
                self.connection.executemany(
                    "INSERT INTO notification_refs(ref,notification_id) VALUES(?,?) "
                    "ON CONFLICT(ref) DO UPDATE SET notification_id=excluded.notification_id,"
                    "updated_at=CURRENT_TIMESTAMP",
                    missing,
                )
                self.connection.commit()
        return [ref for ref, _value in pairs]

    def notification_id(self, ref: str) -> str:
        with self._lock:
            row = self.connection.execute(
                "SELECT notification_id FROM notification_refs WHERE ref=?",
                (ref,),
            ).fetchone()
        return str(row[0]) if row else ""

    def has_notification_delivery(self, delivery_id: str) -> bool:
        with self._lock:
            row = self.connection.execute(
                "SELECT 1 FROM notification_delivery_receipts WHERE delivery_id=?",
                (delivery_id,),
            ).fetchone()
        return row is not None

    def mark_notification_delivery(self, delivery_id: str) -> None:
        with self._lock:
            self.connection.execute(
                "INSERT OR IGNORE INTO notification_delivery_receipts(delivery_id) VALUES(?)",
                (delivery_id,),
            )
            self.connection.commit()

    def close(self) -> None:
        with self._lock:
            if self._payment_connection_owned:
                self.payment_connection.close()
            self.connection.close()
