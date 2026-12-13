"""
db.py — the ONLY place the application talks to MySQL.

* Every read/write goes to the live `logiflow` database (no mock data).
* autocommit=True for single statements: each statement is its own
  transaction, so the UI never reads a stale REPEATABLE-READ snapshot.
* Multi-statement work (e.g. creating an order with its lines) uses
  `transaction()`: START TRANSACTION ... COMMIT, ROLLBACK on any error.
* MySQL error codes are translated into user-friendly messages by
  `friendly_error()` (1062, 1451, 1452, 3819, 1644, ...).
"""
import os
import re
from contextlib import contextmanager

import mysql.connector
import pandas as pd

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "logiflow"),
    "charset": "utf8mb4",
    "collation": "utf8mb4_unicode_ci",
}


def get_connection(autocommit=True):
    conn = mysql.connector.connect(**DB_CONFIG)
    conn.autocommit = autocommit
    return conn


def query(sql, params=None):
    """SELECT -> pandas DataFrame."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, params or ())
        cols = [c[0] for c in cur.description] if cur.description else []
        rows = cur.fetchall()
        return pd.DataFrame(rows, columns=cols)
    finally:
        conn.close()


def scalar(sql, params=None):
    df = query(sql, params)
    return None if df.empty else df.iat[0, 0]


def execute(sql, params=None):
    """Single INSERT/UPDATE/DELETE. Returns (rowcount, lastrowid)."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, params or ())
        return cur.rowcount, cur.lastrowid
    finally:
        conn.close()


def call_procedure(name, args=()):
    """Stored procedures manage their own START TRANSACTION / COMMIT / ROLLBACK."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.callproc(name, args)
        for _ in cur.stored_results():
            pass
    finally:
        conn.close()


@contextmanager
def transaction():
    """Explicit multi-statement transaction (all-or-nothing)."""
    conn = get_connection(autocommit=False)
    cur = conn.cursor()
    try:
        conn.start_transaction()
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------
# Error translation
# ---------------------------------------------------------------------
CONSTRAINT_MESSAGES = {
    # UNIQUE keys (error 1062)
    "uq_customers_email": "A customer with this e-mail already exists.",
    "uq_customers_nationalid": "A customer with this TCKN already exists.",
    "uq_products_sku": "A product with this SKU already exists.",
    "uq_warehouses_name": "A warehouse with this name already exists.",
    "uq_inventory_product_wh": "This product is already stocked in this warehouse - adjust the existing row instead.",
    "uq_orderitems_order_product": "This product is already on the order - change the quantity instead.",
    "uq_shipments_tracking": "This tracking number is already used by another shipment.",
    "uq_invoices_order": "An invoice has already been issued for this order.",
    # CHECK constraints (error 3819)
    "chk_customers_email": "The e-mail address is not valid.",
    "chk_customers_tckn": "TCKN must be 11 digits and cannot start with 0.",
    "chk_products_price": "Price cannot be negative.",
    "chk_products_vat": "VAT rate must be between 0 and 100.",
    "chk_inventory_onhand": "BR-05: stock on hand cannot go below zero.",
    "chk_inventory_reserved": "BR-05: reserved stock cannot exceed stock on hand (or be negative).",
    "chk_orderitems_qty": "BR-03: quantity must be a positive integer.",
    "chk_transfers_diff_wh": "BR-09: source and destination warehouse must be different.",
    "chk_transfers_qty": "BR-10: transfer quantity must be positive.",
    "chk_shipments_dates": "BR-13: delivery date cannot be before the ship date.",
}

FK_PARENT_HINT = {
    "fk_orders_customer": "the customer has orders",
    "fk_inventory_product": "the product has inventory rows",
    "fk_inventory_warehouse": "the warehouse holds inventory",
    "fk_orderitems_product": "the product appears on orders",
    "fk_transfers_product": "the product appears in warehouse transfers",
    "fk_transfers_source": "the warehouse appears in transfers",
    "fk_transfers_destination": "the warehouse appears in transfers",
    "fk_alloc_warehouse": "the warehouse fulfilled orders",
}


def friendly_error(err):
    """Return (title, message) for a mysql.connector.Error."""
    code = getattr(err, "errno", None)
    msg = getattr(err, "msg", str(err))

    if code == 1062:  # ER_DUP_ENTRY
        m = re.search(r"for key '(?:[\w]+\.)?([\w]+)'", msg)
        key = m.group(1) if m else ""
        return ("Duplicate value (MySQL 1062)",
                CONSTRAINT_MESSAGES.get(key, f"This value must be unique ({key})."))
    if code == 1451:  # ER_ROW_IS_REFERENCED_2
        m = re.search(r"CONSTRAINT `(\w+)`", msg)
        hint = FK_PARENT_HINT.get(m.group(1) if m else "", "other records depend on it")
        return ("Cannot delete: record is in use (MySQL 1451)",
                f"ON DELETE RESTRICT blocked this because {hint}. "
                "Deactivate it (soft delete) instead.")
    if code == 1452:  # ER_NO_REFERENCED_ROW_2
        return ("Unknown reference (MySQL 1452)",
                "The referenced record (customer / product / warehouse / order) does not exist.")
    if code in (3819, 4025):  # ER_CHECK_CONSTRAINT_VIOLATED (MySQL / MariaDB)
        m = re.search(r"[Cc]onstraint '?`?(\w+)", msg)
        key = m.group(1) if m else ""
        return ("Business rule violated (MySQL 3819)",
                CONSTRAINT_MESSAGES.get(key, f"CHECK constraint {key} failed."))
    if code == 1644:  # SIGNAL SQLSTATE '45000' from a trigger / procedure
        return ("Rejected by database rule (MySQL 1644)", msg)
    if code == 1048:
        return ("Missing value (MySQL 1048)", msg)
    if code == 1406:
        return ("Value too long (MySQL 1406)", msg)
    if code in (2003, 2005, 1045, 1049):
        return ("Database connection problem",
                f"{msg}. Check DB_HOST / DB_USER / DB_PASSWORD and that 01_schema_ddl.sql was run.")
    return (f"MySQL error {code}", msg)
