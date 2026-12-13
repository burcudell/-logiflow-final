# Schema Evolution Log (Lab 2 → Lab 3)

| # | Change | Type | Reason / rule |
|---|---|---|---|
| 1 | **OrderAllocations** table added (OrderItemID → OrderItems, WarehouseID → Warehouses, AllocatedQuantity, UNIQUE(OrderItemID, WarehouseID)) | New entity / junction | Lab 2 "missing rule" BR-07: no record of which warehouse fulfilled a split order line |
| 2 | **trg_validate_order_status** (BEFORE UPDATE on Orders) | Trigger | Lab 2 "missing rule" BR-12: an ENUM cannot stop illegal jumps such as Pending → Delivered |
| 3 | Customers.**IsActive** added | Column | Lab 2 CRUD matrix promised "Admin Deactivate (IsActive)" but the column was missing from the entity table |
| 4 | Customers.**NationalID** (TCKN, CHAR(11), UNIQUE, CHECK regex) + **vw_customers_masked** | Column + view | Lab 3 KVKK requirement: PII masking |
| 5 | **AuditLog** table + 3 triggers on Customers + **sp_anonymize_customer** | New entity / procedure | Lab 2 AID privacy note recommended an audit table and anonymisation instead of deletion |
| 6 | **Invoices** (1:1 with Orders) + **DocumentSequences** + **sp_issue_invoice** | New entities / procedure | Lab 3 requirement: gapless sequential legal numbering (AUTO_INCREMENT is not gapless) |
| 7 | Products.**VatRate** and OrderItems.**VatRateAtOrder** | Columns | Tax computed in a view; historical rate frozen like UnitPriceAtOrder |
| 8 | UNIQUE(OrderID, ProductID) on OrderItems | Constraint | Prevents duplicate lines for the same product in one order |
| 9 | Shipments.**Carrier**, **CreatedAt**; CHECK (Delivered ⇒ DeliveredAt NOT NULL); shipment state-machine triggers | Columns / constraints / triggers | BR-13 enforced in the database, not only in the application |
| 10 | WarehouseTransfers: CHECK (Completed ⇔ CompletedAt NOT NULL); state-machine + stock-movement triggers | Constraint / triggers | BR-11 (no double completion) and BR-14 (atomic stock movement) |
| 11 | **sp_allocate_order** with SELECT … FOR UPDATE | Procedure | BR-05/06/07: race-free reservation and split allocation |
| 12 | Calculated values moved to **views**: vw_inventory_status, vw_order_totals, vw_order_fulfillment, vw_invoice_register, vw_sales_monthly | Views (Steve Conger) | Lab 2 Decision 3 excluded AvailableStock / TotalOrderAmount; Lab 3 now computes them dynamically |
| 13 | Orders, Shipments, Transfers, Invoices: BEFORE DELETE triggers block hard deletes | Triggers | Legal / audit records are cancelled, never deleted |
| 14 | Warehouses: UNIQUE(WarehouseName) | Constraint | Prevents duplicate depots |
| 15 | Database pinned to `utf8mb4` / `utf8mb4_unicode_ci` | Physical | Turkish characters; avoids collation mix errors (1270) between Workbench and the app |

Entity count: 8 (Lab 2) → 12 (Lab 3).
