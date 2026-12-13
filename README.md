# LogiFlow E-Commerce — Multi-Warehouse & Smart Order Fulfillment Engine

**Database Systems I — Fall 2026 — Lab 3 Final Project (Haliç University, Computer Engineering)**

LogiFlow is a relational order-fulfilment engine that splits customer orders across multiple warehouses,
reserves stock safely under concurrency, moves stock between warehouses and issues legally numbered
invoices. All business rules (BR-01 … BR-20) are enforced **inside MySQL** (constraints, triggers,
stored procedures); a Streamlit client provides the live CRUD interface and analytics dashboard.

| Role | Member |
|---|---|
| Business Owner (BO) | Faruk Emre Özkan |
| Database Designer (DD) | Gülenay Ceren Albayrak |
| AI Developer (AID) | Talha Yılmaz |
| Client & Endpoint Developer (CED) | Burcu Kazaz |

---

## Repository layout

```
sql/
  01_schema_ddl.sql          12 tables, 23 triggers, 3 stored procedures, 6 views (run first)
  02_data_seed.sql           coherent seed data: 64 orders, 138 order lines, 16 transfers, 51 invoices ...
  03_business_queries.sql    8 analytics queries (JOIN / CTE / window functions), 5 audits, FOR UPDATE demo
app/
  app.py                     Streamlit client (CRUD, lifecycle, dashboard, integrity tests)
  db.py                      MySQL access layer + error translation (1062 / 1451 / 1452 / 3819 / 1644)
tools/
  generate_seed.py           regenerates 02_data_seed.sql deterministically
  generate_erd.py            regenerates the Crow's Foot ERD from the live information_schema
  verify_rules.py            runs one test per business rule BR-01..BR-20 (creates test rows: re-run 01 + 02 afterwards)
  concurrency_lock_wait.py   two sessions, SELECT ... FOR UPDATE: session B waits for A's COMMIT
  concurrency_race_test.py   two simultaneous sp_allocate_order calls for the last unit (re-run 01 + 02 afterwards)
docs/
  ERD_logiflow.png / .svg    physical ERD (generated)
  SCHEMA_CHANGELOG.md        Lab 2 -> Lab 3 changes
requirements.txt
```

## Requirements

* **MySQL Server 8.0.16 or newer** (CHECK constraints are only enforced from 8.0.16; MariaDB/XAMPP is not supported)
* MySQL Workbench 8.x (optional, for running the scripts)
* Python 3.10+

## Setup (5 minutes)

### 1. Create the database

**MySQL Workbench:** open each file and press the ⚡ *Execute* button (run the whole script, not just one line), in this order:

1. `sql/01_schema_ddl.sql` — drops and recreates the `logiflow` database
2. `sql/02_data_seed.sql` — loads the data; the last result grid shows the row counts per table

**Command line (alternative):**

```bash
mysql -u root -p < sql/01_schema_ddl.sql
mysql -u root -p < sql/02_data_seed.sql
```

Re-running `01` and then `02` always gives you a clean, identical database (useful right before the demo).

### 2. Install the Python packages

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate        macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Tell the app your MySQL password and start it

The app reads the connection from environment variables (defaults: `127.0.0.1`, port `3306`, user `root`,
database `logiflow`, empty password).

```bash
# Windows PowerShell
$env:DB_PASSWORD="your_mysql_password"
streamlit run app/app.py

# macOS / Linux
DB_PASSWORD="your_mysql_password" streamlit run app/app.py
```

Optional variables: `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_NAME`.
Run the command from the **repository root**. The browser opens at <http://localhost:8501>.

---

## What the application demonstrates

| Screen | Tables / views | Operations |
|---|---|---|
| Dashboard | `vw_sales_monthly`, `vw_order_totals`, `vw_inventory_status` | live KPIs and charts |
| Orders | Orders, OrderItems, OrderAllocations, Shipments, Invoices | create (1 transaction), confirm, **allocate (`sp_allocate_order`)**, process, invoice, ship, deliver, cancel, edit lines while Pending |
| Customers | Customers, `vw_customers_masked` | CRUD, soft delete, **KVKK anonymisation**, masked view by default |
| Products / Warehouses | Products, Warehouses | CRUD, soft delete, hard delete blocked by FK (1451) |
| Inventory | Inventory, `vw_inventory_status` | stock a product, adjust, remove empty rows |
| Warehouse Transfers | WarehouseTransfers, Inventory | create, dispatch, complete, cancel (stock moves by trigger) |
| Invoices & Compliance | Invoices, DocumentSequences, AuditLog | gapless numbering audit, cancellation, audit trail |
| Integrity Tests | all | one click per MySQL error class: 1062, 1451, 1452, 3819, 1644 |

## Concurrency demo (two Workbench tabs)

Product 26 (`LGF-DEMO-01`) has exactly **one** unit. Follow *Part C* of `03_business_queries.sql`:
Tab A locks the row with `SELECT … FOR UPDATE` and reserves the unit; Tab B's `SELECT … FOR UPDATE`
waits until Tab A commits, then sees 0 available and its `UPDATE` affects 0 rows → `ROLLBACK`.
The last statement of the file resets the demo row.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `1045 Access denied` | wrong `DB_PASSWORD` |
| `1049 Unknown database 'logiflow'` | run `01_schema_ddl.sql` first |
| `1270 Illegal mix of collations` | re-run `01_schema_ddl.sql` (it pins `utf8mb4_unicode_ci`) |
| Workbench: *Error Code 1175 safe update mode* | Edit → Preferences → SQL Editor → untick *Safe Updates*, reconnect |
| CHECK constraints not enforced | MySQL older than 8.0.16 — upgrade |
