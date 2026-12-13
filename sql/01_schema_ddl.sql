-- =====================================================================
--  LogiFlow E-Commerce: Multi-Warehouse & Smart Order Fulfillment Engine
--  Database Systems I — Fall 2026 — Lab 3 Final
--  01_schema_ddl.sql  —  Master DDL (tables, constraints, triggers,
--                        stored procedures, Steve Conger views)
--  Target: MySQL 8.0.16+ (CHECK constraints enforced), InnoDB, utf8mb4
--  Run:    whole file at once in MySQL Workbench (lightning icon) or
--          mysql -u root -p < 01_schema_ddl.sql
-- =====================================================================

-- Pin the connection collation BEFORE creating anything: views, triggers and
-- procedures remember the collation of the session that created them, and
-- MySQL 8 clients default to utf8mb4_0900_ai_ci (-> error 1270 "Illegal mix
-- of collations" when the application connects with utf8mb4_unicode_ci).
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

DROP DATABASE IF EXISTS logiflow;
CREATE DATABASE logiflow
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;
USE logiflow;

-- =====================================================================
-- 1. CORE MASTER TABLES
-- =====================================================================

-- ---------------------------------------------------------------------
-- Customers  (PII lives ONLY here — KVKK/GDPR scope)
-- Lab 3 change: + NationalID (TCKN), + IsActive (soft delete promised
-- in the Lab 2 CRUD matrix but missing from the Lab 2 entity table)
-- ---------------------------------------------------------------------
CREATE TABLE Customers (
    CustomerID   INT           NOT NULL AUTO_INCREMENT,
    FullName     VARCHAR(100)  NOT NULL,
    Email        VARCHAR(255)  NOT NULL,
    Phone        VARCHAR(20)   NULL,
    NationalID   CHAR(11)      NULL COMMENT 'TCKN - PII, never shown unmasked in reports',
    IsActive     BOOLEAN       NOT NULL DEFAULT TRUE,
    CreatedAt    TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_customers PRIMARY KEY (CustomerID),
    CONSTRAINT uq_customers_email UNIQUE (Email),
    CONSTRAINT uq_customers_nationalid UNIQUE (NationalID),
    CONSTRAINT chk_customers_email CHECK (Email LIKE '%_@_%._%'),
    CONSTRAINT chk_customers_tckn CHECK (NationalID IS NULL OR NationalID REGEXP '^[1-9][0-9]{10}$')
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- Products  (Lab 3 change: + VatRate for tax computation in views)
-- ---------------------------------------------------------------------
CREATE TABLE Products (
    ProductID    INT            NOT NULL AUTO_INCREMENT,
    SKU          VARCHAR(50)    NOT NULL,
    ProductName  VARCHAR(150)   NOT NULL,
    Description  VARCHAR(500)   NULL,
    UnitPrice    DECIMAL(10,2)  NOT NULL,
    VatRate      DECIMAL(5,2)   NOT NULL DEFAULT 20.00 COMMENT 'KDV percentage',
    IsActive     BOOLEAN        NOT NULL DEFAULT TRUE,
    CONSTRAINT pk_products PRIMARY KEY (ProductID),
    CONSTRAINT uq_products_sku UNIQUE (SKU),
    CONSTRAINT chk_products_price CHECK (UnitPrice >= 0),
    CONSTRAINT chk_products_vat CHECK (VatRate >= 0 AND VatRate <= 100)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- Warehouses
-- ---------------------------------------------------------------------
CREATE TABLE Warehouses (
    WarehouseID    INT           NOT NULL AUTO_INCREMENT,
    WarehouseName  VARCHAR(100)  NOT NULL,
    City           VARCHAR(100)  NOT NULL,
    Address        VARCHAR(255)  NOT NULL,
    IsActive       BOOLEAN       NOT NULL DEFAULT TRUE,
    CONSTRAINT pk_warehouses PRIMARY KEY (WarehouseID),
    CONSTRAINT uq_warehouses_name UNIQUE (WarehouseName)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- Inventory  — junction table resolving Products M:N Warehouses
-- BR-04, BR-05.  Available stock is NOT stored (Conger) -> vw_inventory_status
-- ---------------------------------------------------------------------
CREATE TABLE Inventory (
    InventoryID       INT        NOT NULL AUTO_INCREMENT,
    ProductID         INT        NOT NULL,
    WarehouseID       INT        NOT NULL,
    QuantityOnHand    INT        NOT NULL DEFAULT 0,
    QuantityReserved  INT        NOT NULL DEFAULT 0,
    UpdatedAt         TIMESTAMP  NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT pk_inventory PRIMARY KEY (InventoryID),
    CONSTRAINT uq_inventory_product_wh UNIQUE (ProductID, WarehouseID),
    CONSTRAINT fk_inventory_product FOREIGN KEY (ProductID)
        REFERENCES Products (ProductID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_inventory_warehouse FOREIGN KEY (WarehouseID)
        REFERENCES Warehouses (WarehouseID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_inventory_onhand CHECK (QuantityOnHand >= 0),
    CONSTRAINT chk_inventory_reserved CHECK (QuantityReserved >= 0 AND QuantityReserved <= QuantityOnHand)
) ENGINE=InnoDB;

-- =====================================================================
-- 2. ORDER LIFECYCLE TABLES
-- =====================================================================

-- ---------------------------------------------------------------------
-- Orders  (BR-01, BR-12).  Order total is NOT stored -> vw_order_totals
-- ---------------------------------------------------------------------
CREATE TABLE Orders (
    OrderID     INT        NOT NULL AUTO_INCREMENT,
    CustomerID  INT        NOT NULL,
    OrderDate   TIMESTAMP  NOT NULL DEFAULT CURRENT_TIMESTAMP,
    Status      ENUM('Pending','Confirmed','Allocated','Processing',
                     'Shipped','Delivered','Cancelled') NOT NULL DEFAULT 'Pending',
    CONSTRAINT pk_orders PRIMARY KEY (OrderID),
    CONSTRAINT fk_orders_customer FOREIGN KEY (CustomerID)
        REFERENCES Customers (CustomerID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    INDEX ix_orders_status (Status),
    INDEX ix_orders_date (OrderDate)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- OrderItems — junction table resolving Orders M:N Products (BR-02, BR-03)
-- Lab 3 change: + VatRateAtOrder (historical tax, same logic as price),
--               + UNIQUE(OrderID, ProductID) (one line per product)
-- ---------------------------------------------------------------------
CREATE TABLE OrderItems (
    OrderItemID       INT            NOT NULL AUTO_INCREMENT,
    OrderID           INT            NOT NULL,
    ProductID         INT            NOT NULL,
    Quantity          INT            NOT NULL,
    UnitPriceAtOrder  DECIMAL(10,2)  NOT NULL COMMENT 'Auto-filled from Products if omitted',
    VatRateAtOrder    DECIMAL(5,2)   NOT NULL COMMENT 'Auto-filled from Products if omitted',
    CONSTRAINT pk_orderitems PRIMARY KEY (OrderItemID),
    CONSTRAINT uq_orderitems_order_product UNIQUE (OrderID, ProductID),
    CONSTRAINT fk_orderitems_order FOREIGN KEY (OrderID)
        REFERENCES Orders (OrderID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_orderitems_product FOREIGN KEY (ProductID)
        REFERENCES Products (ProductID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_orderitems_qty CHECK (Quantity > 0),
    CONSTRAINT chk_orderitems_price CHECK (UnitPriceAtOrder >= 0),
    CONSTRAINT chk_orderitems_vat CHECK (VatRateAtOrder >= 0 AND VatRateAtOrder <= 100)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- OrderAllocations — NEW in Lab 3 (promised in Lab 2, BR-07)
-- Records which warehouse(s) fulfil each order line (split fulfilment).
-- Junction between OrderItems and Warehouses.
-- ---------------------------------------------------------------------
CREATE TABLE OrderAllocations (
    AllocationID       INT        NOT NULL AUTO_INCREMENT,
    OrderItemID        INT        NOT NULL,
    WarehouseID        INT        NOT NULL,
    AllocatedQuantity  INT        NOT NULL,
    AllocatedAt        TIMESTAMP  NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_orderallocations PRIMARY KEY (AllocationID),
    CONSTRAINT uq_alloc_item_wh UNIQUE (OrderItemID, WarehouseID),
    CONSTRAINT fk_alloc_orderitem FOREIGN KEY (OrderItemID)
        REFERENCES OrderItems (OrderItemID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_alloc_warehouse FOREIGN KEY (WarehouseID)
        REFERENCES Warehouses (WarehouseID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_alloc_qty CHECK (AllocatedQuantity > 0)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- Shipments (BR-08, BR-13)
-- ---------------------------------------------------------------------
CREATE TABLE Shipments (
    ShipmentID      INT           NOT NULL AUTO_INCREMENT,
    OrderID         INT           NOT NULL,
    TrackingNumber  VARCHAR(100)  NOT NULL,
    Carrier         VARCHAR(50)   NOT NULL DEFAULT 'Yurtici Kargo',
    ShipmentStatus  ENUM('Preparing','Shipped','InTransit','Delivered','Cancelled')
                    NOT NULL DEFAULT 'Preparing',
    CreatedAt       TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ShippedAt       TIMESTAMP     NULL,
    DeliveredAt     TIMESTAMP     NULL,
    CONSTRAINT pk_shipments PRIMARY KEY (ShipmentID),
    CONSTRAINT uq_shipments_tracking UNIQUE (TrackingNumber),
    CONSTRAINT fk_shipments_order FOREIGN KEY (OrderID)
        REFERENCES Orders (OrderID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_shipments_dates CHECK (DeliveredAt IS NULL OR (ShippedAt IS NOT NULL AND DeliveredAt >= ShippedAt)),
    CONSTRAINT chk_shipments_delivered CHECK (ShipmentStatus <> 'Delivered' OR DeliveredAt IS NOT NULL)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- WarehouseTransfers (BR-09, BR-10, BR-11, BR-14)
-- Two FKs to the same parent (Warehouses): source & destination
-- ---------------------------------------------------------------------
CREATE TABLE WarehouseTransfers (
    TransferID              INT        NOT NULL AUTO_INCREMENT,
    ProductID               INT        NOT NULL,
    SourceWarehouseID       INT        NOT NULL,
    DestinationWarehouseID  INT        NOT NULL,
    Quantity                INT        NOT NULL,
    TransferStatus          ENUM('Pending','InTransit','Completed','Cancelled')
                            NOT NULL DEFAULT 'Pending',
    CreatedAt               TIMESTAMP  NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CompletedAt             TIMESTAMP  NULL,
    CONSTRAINT pk_transfers PRIMARY KEY (TransferID),
    CONSTRAINT fk_transfers_product FOREIGN KEY (ProductID)
        REFERENCES Products (ProductID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_transfers_source FOREIGN KEY (SourceWarehouseID)
        REFERENCES Warehouses (WarehouseID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_transfers_destination FOREIGN KEY (DestinationWarehouseID)
        REFERENCES Warehouses (WarehouseID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_transfers_diff_wh CHECK (SourceWarehouseID <> DestinationWarehouseID),
    CONSTRAINT chk_transfers_qty CHECK (Quantity > 0),
    CONSTRAINT chk_transfers_completed CHECK ((TransferStatus = 'Completed') = (CompletedAt IS NOT NULL))
) ENGINE=InnoDB;

-- =====================================================================
-- 3. LEGAL / COMPLIANCE TABLES  (NEW in Lab 3)
-- =====================================================================

-- ---------------------------------------------------------------------
-- DocumentSequences — counter used for GAPLESS legal numbering.
-- AUTO_INCREMENT is NOT gapless (a rolled-back insert burns a value),
-- so invoice numbers are taken from this row under SELECT ... FOR UPDATE.
-- ---------------------------------------------------------------------
CREATE TABLE DocumentSequences (
    SequenceName  VARCHAR(30)  NOT NULL,
    FiscalYear    SMALLINT     NOT NULL,
    Prefix        VARCHAR(10)  NOT NULL,
    NextValue     INT          NOT NULL DEFAULT 1,
    CONSTRAINT pk_docseq PRIMARY KEY (SequenceName, FiscalYear),
    CONSTRAINT chk_docseq_next CHECK (NextValue >= 1)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- Invoices — 1:1 with Orders (UNIQUE OrderID). Never deleted, only
-- cancelled (Turkish Commercial Code / VUK retention).
-- Totals are NOT stored -> vw_invoice_register computes them.
-- ---------------------------------------------------------------------
CREATE TABLE Invoices (
    InvoiceID   INT          NOT NULL AUTO_INCREMENT,
    InvoiceNo   VARCHAR(20)  NOT NULL COMMENT 'e.g. LGF2026000001',
    FiscalYear  SMALLINT     NOT NULL,
    SequenceNo  INT          NOT NULL,
    OrderID     INT          NOT NULL,
    IssuedAt    TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    Status      ENUM('Issued','Cancelled') NOT NULL DEFAULT 'Issued',
    CONSTRAINT pk_invoices PRIMARY KEY (InvoiceID),
    CONSTRAINT uq_invoices_no UNIQUE (InvoiceNo),
    CONSTRAINT uq_invoices_year_seq UNIQUE (FiscalYear, SequenceNo),
    CONSTRAINT uq_invoices_order UNIQUE (OrderID),
    CONSTRAINT fk_invoices_order FOREIGN KEY (OrderID)
        REFERENCES Orders (OrderID) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_invoices_seq CHECK (SequenceNo >= 1)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- AuditLog — KVKK accountability: who touched personal data, when.
-- Stores WHICH fields changed, never the personal values themselves.
-- No FK on RecordID on purpose: the log must survive the record.
-- ---------------------------------------------------------------------
CREATE TABLE AuditLog (
    AuditID    BIGINT        NOT NULL AUTO_INCREMENT,
    TableName  VARCHAR(64)   NOT NULL,
    RecordID   INT           NOT NULL,
    Action     ENUM('INSERT','UPDATE','DELETE','ANONYMIZE') NOT NULL,
    Details    VARCHAR(255)  NULL,
    DbUser     VARCHAR(100)  NOT NULL,
    ChangedAt  TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_auditlog PRIMARY KEY (AuditID),
    INDEX ix_audit_table_record (TableName, RecordID)
) ENGINE=InnoDB;

INSERT INTO DocumentSequences (SequenceName, FiscalYear, Prefix, NextValue)
VALUES ('INVOICE', 2026, 'LGF', 1),
       ('INVOICE', 2027, 'LGF', 1);

-- =====================================================================
-- 4. TRIGGERS  (business rules that a CHECK cannot express)
-- =====================================================================
DELIMITER $$

-- ---------- Customers: audit trail (KVKK) ----------------------------
CREATE TRIGGER trg_customers_ai AFTER INSERT ON Customers
FOR EACH ROW
BEGIN
    INSERT INTO AuditLog (TableName, RecordID, Action, Details, DbUser)
    VALUES ('Customers', NEW.CustomerID, 'INSERT', 'customer created', CURRENT_USER());
END$$

CREATE TRIGGER trg_customers_au AFTER UPDATE ON Customers
FOR EACH ROW
BEGIN
    DECLARE v_fields VARCHAR(255) DEFAULT '';
    IF NOT (OLD.FullName <=> NEW.FullName)     THEN SET v_fields = CONCAT(v_fields, 'FullName '); END IF;
    IF NOT (OLD.Email <=> NEW.Email)           THEN SET v_fields = CONCAT(v_fields, 'Email '); END IF;
    IF NOT (OLD.Phone <=> NEW.Phone)           THEN SET v_fields = CONCAT(v_fields, 'Phone '); END IF;
    IF NOT (OLD.NationalID <=> NEW.NationalID) THEN SET v_fields = CONCAT(v_fields, 'NationalID '); END IF;
    IF NOT (OLD.IsActive <=> NEW.IsActive)     THEN SET v_fields = CONCAT(v_fields, 'IsActive '); END IF;
    IF v_fields <> '' THEN
        INSERT INTO AuditLog (TableName, RecordID, Action, Details, DbUser)
        VALUES ('Customers', NEW.CustomerID, 'UPDATE',
                CONCAT('changed: ', TRIM(v_fields)), CURRENT_USER());
    END IF;
END$$

CREATE TRIGGER trg_customers_ad AFTER DELETE ON Customers
FOR EACH ROW
BEGIN
    INSERT INTO AuditLog (TableName, RecordID, Action, Details, DbUser)
    VALUES ('Customers', OLD.CustomerID, 'DELETE', 'customer hard-deleted', CURRENT_USER());
END$$

-- ---------- Orders -----------------------------------------------------
-- New orders always start as 'Pending' and only for active customers.
CREATE TRIGGER trg_orders_bi BEFORE INSERT ON Orders
FOR EACH ROW
BEGIN
    DECLARE v_active BOOLEAN;
    IF NEW.Status <> 'Pending' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-12: a new order must start in status Pending';
    END IF;
    SELECT IsActive INTO v_active FROM Customers WHERE CustomerID = NEW.CustomerID;
    IF v_active = FALSE THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-01: inactive customers cannot place orders';
    END IF;
END$$

-- BR-12 state machine + BR-02 (cannot confirm an empty order)
CREATE TRIGGER trg_validate_order_status BEFORE UPDATE ON Orders
FOR EACH ROW
BEGIN
    DECLARE v_items INT;
    DECLARE v_msg VARCHAR(255);

    IF NEW.CustomerID <> OLD.CustomerID THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-01: the customer of an existing order cannot be changed';
    END IF;

    IF NEW.Status <> OLD.Status THEN
        IF NOT (
               (OLD.Status = 'Pending'    AND NEW.Status IN ('Confirmed','Cancelled'))
            OR (OLD.Status = 'Confirmed'  AND NEW.Status IN ('Allocated','Cancelled'))
            OR (OLD.Status = 'Allocated'  AND NEW.Status IN ('Processing','Cancelled'))
            OR (OLD.Status = 'Processing' AND NEW.Status IN ('Shipped','Cancelled'))
            OR (OLD.Status = 'Shipped'    AND NEW.Status = 'Delivered')
        ) THEN
            SET v_msg = CONCAT('BR-12: illegal order status transition ',
                               OLD.Status, ' -> ', NEW.Status);
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
        END IF;

        IF NEW.Status = 'Confirmed' THEN
            SELECT COUNT(*) INTO v_items FROM OrderItems WHERE OrderID = NEW.OrderID;
            IF v_items = 0 THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'BR-02: an order needs at least one item before confirmation';
            END IF;
        END IF;
    END IF;
END$$

-- Stock side-effects of order status changes (same transaction as the UPDATE):
--  * Cancelled after allocation  -> release the reservation
--  * Shipped                     -> goods physically leave: OnHand and Reserved both drop
CREATE TRIGGER trg_orders_au AFTER UPDATE ON Orders
FOR EACH ROW
BEGIN
    IF NEW.Status <> OLD.Status THEN
        IF NEW.Status = 'Cancelled' AND OLD.Status IN ('Allocated','Processing') THEN
            UPDATE Inventory i
            JOIN (SELECT oa.WarehouseID, oi.ProductID, SUM(oa.AllocatedQuantity) AS q
                    FROM OrderAllocations oa
                    JOIN OrderItems oi ON oi.OrderItemID = oa.OrderItemID
                   WHERE oi.OrderID = NEW.OrderID
                   GROUP BY oa.WarehouseID, oi.ProductID) a
              ON a.ProductID = i.ProductID AND a.WarehouseID = i.WarehouseID
            SET i.QuantityReserved = i.QuantityReserved - a.q;
        ELSEIF NEW.Status = 'Shipped' THEN
            UPDATE Inventory i
            JOIN (SELECT oa.WarehouseID, oi.ProductID, SUM(oa.AllocatedQuantity) AS q
                    FROM OrderAllocations oa
                    JOIN OrderItems oi ON oi.OrderItemID = oa.OrderItemID
                   WHERE oi.OrderID = NEW.OrderID
                   GROUP BY oa.WarehouseID, oi.ProductID) a
              ON a.ProductID = i.ProductID AND a.WarehouseID = i.WarehouseID
            SET i.QuantityReserved = i.QuantityReserved - a.q,
                i.QuantityOnHand   = i.QuantityOnHand   - a.q;
        END IF;
    END IF;
END$$

-- Orders are legal records: never hard-deleted (Lab 2 CRUD matrix)
CREATE TRIGGER trg_orders_bd BEFORE DELETE ON Orders
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'BR-12: orders cannot be deleted, cancel them instead';
END$$

-- ---------- OrderItems: editable only while the order is Pending ------
CREATE TRIGGER trg_orderitems_bi BEFORE INSERT ON OrderItems
FOR EACH ROW
BEGIN
    DECLARE v_status VARCHAR(20);
    DECLARE v_active BOOLEAN;
    DECLARE v_price DECIMAL(10,2);
    DECLARE v_vat DECIMAL(5,2);

    SELECT Status INTO v_status FROM Orders WHERE OrderID = NEW.OrderID;
    IF v_status IS NOT NULL AND v_status <> 'Pending' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-12: items can only be added while the order is Pending';
    END IF;

    SELECT IsActive, UnitPrice, VatRate INTO v_active, v_price, v_vat
      FROM Products WHERE ProductID = NEW.ProductID;
    IF v_active = FALSE THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Inactive (soft-deleted) products cannot be ordered';
    END IF;

    -- freeze historical price and tax rate (copied, not referenced)
    IF NEW.UnitPriceAtOrder IS NULL THEN SET NEW.UnitPriceAtOrder = v_price; END IF;
    IF NEW.VatRateAtOrder  IS NULL THEN SET NEW.VatRateAtOrder  = v_vat;   END IF;
END$$

CREATE TRIGGER trg_orderitems_bu BEFORE UPDATE ON OrderItems
FOR EACH ROW
BEGIN
    DECLARE v_status VARCHAR(20);
    SELECT Status INTO v_status FROM Orders WHERE OrderID = OLD.OrderID;
    IF v_status <> 'Pending' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-12: items are locked once the order leaves Pending';
    END IF;
    IF NEW.OrderID <> OLD.OrderID THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'An order item cannot be moved to another order';
    END IF;
END$$

CREATE TRIGGER trg_orderitems_bd BEFORE DELETE ON OrderItems
FOR EACH ROW
BEGIN
    DECLARE v_status VARCHAR(20);
    SELECT Status INTO v_status FROM Orders WHERE OrderID = OLD.OrderID;
    IF v_status <> 'Pending' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-12: items are locked once the order leaves Pending';
    END IF;
END$$

-- ---------- OrderAllocations: BR-07 (never allocate more than ordered)
CREATE TRIGGER trg_alloc_bi BEFORE INSERT ON OrderAllocations
FOR EACH ROW
BEGIN
    DECLARE v_ordered INT;
    DECLARE v_already INT;
    SELECT Quantity INTO v_ordered FROM OrderItems WHERE OrderItemID = NEW.OrderItemID;
    SELECT COALESCE(SUM(AllocatedQuantity), 0) INTO v_already
      FROM OrderAllocations WHERE OrderItemID = NEW.OrderItemID;
    IF v_already + NEW.AllocatedQuantity > v_ordered THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-07: total allocation would exceed the ordered quantity';
    END IF;
END$$

CREATE TRIGGER trg_alloc_bu BEFORE UPDATE ON OrderAllocations
FOR EACH ROW
BEGIN
    IF NEW.OrderItemID <> OLD.OrderItemID OR NEW.WarehouseID <> OLD.WarehouseID
       OR NEW.AllocatedQuantity <> OLD.AllocatedQuantity THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-07: allocations are immutable; cancel the order instead';
    END IF;
END$$

CREATE TRIGGER trg_alloc_bd BEFORE DELETE ON OrderAllocations
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'BR-07: allocations are kept as fulfilment history';
END$$

-- ---------- Shipments: BR-08 / BR-13 state machine ---------------------
CREATE TRIGGER trg_shipments_bi BEFORE INSERT ON Shipments
FOR EACH ROW
BEGIN
    DECLARE v_status VARCHAR(20);
    SELECT Status INTO v_status FROM Orders WHERE OrderID = NEW.OrderID;
    IF NEW.ShipmentStatus <> 'Preparing' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-13: a new shipment must start in status Preparing';
    END IF;
    IF v_status IS NOT NULL AND v_status <> 'Processing' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-08: a shipment can only be created for an order in Processing';
    END IF;
END$$

CREATE TRIGGER trg_shipments_bu BEFORE UPDATE ON Shipments
FOR EACH ROW
BEGIN
    DECLARE v_msg VARCHAR(255);
    IF NEW.OrderID <> OLD.OrderID THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'A shipment cannot be moved to another order';
    END IF;
    IF NEW.ShipmentStatus <> OLD.ShipmentStatus THEN
        IF NOT (
               (OLD.ShipmentStatus = 'Preparing' AND NEW.ShipmentStatus IN ('Shipped','Cancelled'))
            OR (OLD.ShipmentStatus = 'Shipped'   AND NEW.ShipmentStatus IN ('InTransit','Delivered'))
            OR (OLD.ShipmentStatus = 'InTransit' AND NEW.ShipmentStatus = 'Delivered')
        ) THEN
            SET v_msg = CONCAT('BR-13: illegal shipment status transition ',
                               OLD.ShipmentStatus, ' -> ', NEW.ShipmentStatus);
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
        END IF;
        IF NEW.ShipmentStatus = 'Shipped' AND NEW.ShippedAt IS NULL THEN
            SET NEW.ShippedAt = CURRENT_TIMESTAMP;
        END IF;
        IF NEW.ShipmentStatus = 'Delivered' AND NEW.DeliveredAt IS NULL THEN
            SET NEW.DeliveredAt = CURRENT_TIMESTAMP;
        END IF;
    END IF;
END$$

-- Shipment status drives the order status (and therefore stock, via trg_orders_au)
CREATE TRIGGER trg_shipments_au AFTER UPDATE ON Shipments
FOR EACH ROW
BEGIN
    IF NEW.ShipmentStatus <> OLD.ShipmentStatus THEN
        IF NEW.ShipmentStatus = 'Shipped' THEN
            UPDATE Orders SET Status = 'Shipped' WHERE OrderID = NEW.OrderID;
        ELSEIF NEW.ShipmentStatus = 'Delivered' THEN
            UPDATE Orders SET Status = 'Delivered' WHERE OrderID = NEW.OrderID;
        END IF;
    END IF;
END$$

CREATE TRIGGER trg_shipments_bd BEFORE DELETE ON Shipments
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'BR-13: shipment records are permanent and cannot be deleted';
END$$

-- ---------- WarehouseTransfers: BR-11 / BR-14 --------------------------
CREATE TRIGGER trg_transfers_bi BEFORE INSERT ON WarehouseTransfers
FOR EACH ROW
BEGIN
    IF NEW.TransferStatus <> 'Pending' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'BR-11: a new transfer must start in status Pending';
    END IF;
END$$

CREATE TRIGGER trg_transfers_bu BEFORE UPDATE ON WarehouseTransfers
FOR EACH ROW
BEGIN
    DECLARE v_msg VARCHAR(255);
    IF NEW.ProductID <> OLD.ProductID OR NEW.Quantity <> OLD.Quantity
       OR NEW.SourceWarehouseID <> OLD.SourceWarehouseID
       OR NEW.DestinationWarehouseID <> OLD.DestinationWarehouseID THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Transfer details are immutable once created';
    END IF;
    IF NEW.TransferStatus <> OLD.TransferStatus THEN
        IF OLD.TransferStatus IN ('Completed','Cancelled') THEN
            SET v_msg = CONCAT('BR-11: transfer is already ', OLD.TransferStatus,
                               ' and cannot change again');
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
        END IF;
        IF NOT (
               (OLD.TransferStatus = 'Pending'   AND NEW.TransferStatus IN ('InTransit','Cancelled'))
            OR (OLD.TransferStatus = 'InTransit' AND NEW.TransferStatus = 'Completed')
        ) THEN
            SET v_msg = CONCAT('BR-11: illegal transfer status transition ',
                               OLD.TransferStatus, ' -> ', NEW.TransferStatus);
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
        END IF;
        IF NEW.TransferStatus = 'Completed' AND NEW.CompletedAt IS NULL THEN
            SET NEW.CompletedAt = CURRENT_TIMESTAMP;
        END IF;
    ELSEIF OLD.TransferStatus IN ('Completed','Cancelled') THEN
        -- re-submitting 'Completed' on a completed transfer (double click)
        SET v_msg = CONCAT('BR-11: transfer is already ', OLD.TransferStatus,
                           ' and cannot be processed again');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END$$

-- BR-14: stock moves happen in the SAME transaction as the status change
--   Pending   -> InTransit : goods leave source (only from AVAILABLE stock)
--   InTransit -> Completed : goods arrive at destination
CREATE TRIGGER trg_transfers_au AFTER UPDATE ON WarehouseTransfers
FOR EACH ROW
BEGIN
    IF NEW.TransferStatus <> OLD.TransferStatus THEN
        IF NEW.TransferStatus = 'InTransit' THEN
            UPDATE Inventory
               SET QuantityOnHand = QuantityOnHand - NEW.Quantity
             WHERE ProductID = NEW.ProductID
               AND WarehouseID = NEW.SourceWarehouseID
               AND QuantityOnHand - QuantityReserved >= NEW.Quantity;
            IF ROW_COUNT() = 0 THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'BR-14: not enough AVAILABLE stock at the source warehouse';
            END IF;
        ELSEIF NEW.TransferStatus = 'Completed' THEN
            INSERT INTO Inventory (ProductID, WarehouseID, QuantityOnHand, QuantityReserved)
            VALUES (NEW.ProductID, NEW.DestinationWarehouseID, NEW.Quantity, 0)
            ON DUPLICATE KEY UPDATE QuantityOnHand = QuantityOnHand + NEW.Quantity;
        END IF;
    END IF;
END$$

CREATE TRIGGER trg_transfers_bd BEFORE DELETE ON WarehouseTransfers
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'BR-11: transfers are audit records; cancel instead of deleting';
END$$

-- ---------- Invoices: legal records -----------------------------------
CREATE TRIGGER trg_invoices_bu BEFORE UPDATE ON Invoices
FOR EACH ROW
BEGIN
    IF NEW.InvoiceNo <> OLD.InvoiceNo OR NEW.SequenceNo <> OLD.SequenceNo
       OR NEW.FiscalYear <> OLD.FiscalYear OR NEW.OrderID <> OLD.OrderID THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Legal numbering: invoice number/order cannot be changed';
    END IF;
    IF OLD.Status = 'Cancelled' AND NEW.Status <> 'Cancelled' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'A cancelled invoice cannot be re-activated';
    END IF;
END$$

CREATE TRIGGER trg_invoices_bd BEFORE DELETE ON Invoices
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Legal numbering: invoices cannot be deleted (gapless sequence)';
END$$

-- =====================================================================
-- 5. STORED PROCEDURES  (multi-statement transactions with row locks)
-- =====================================================================

-- ---------------------------------------------------------------------
-- sp_allocate_order — the core "smart fulfilment" routine (BR-05/06/07)
-- Locks every Inventory row of each product with SELECT ... FOR UPDATE,
-- verifies total availability, then splits the line across warehouses,
-- largest available stock first. All-or-nothing (ROLLBACK on any error).
-- Items are processed in ProductID order so that two concurrent orders
-- always lock rows in the same order -> no deadlock cycle.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_allocate_order(IN p_order_id INT)
BEGIN
    DECLARE v_status     VARCHAR(20);
    DECLARE v_item_id    INT;
    DECLARE v_product_id INT;
    DECLARE v_qty        INT;
    DECLARE v_remaining  INT;
    DECLARE v_total_av   INT;
    DECLARE v_wh_id      INT;
    DECLARE v_wh_av      INT;
    DECLARE v_take       INT;
    DECLARE v_last_pid   INT DEFAULT 0;
    DECLARE v_msg        VARCHAR(255);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT Status INTO v_status FROM Orders WHERE OrderID = p_order_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Order not found';
    END IF;
    IF v_status <> 'Confirmed' THEN
        SET v_msg = CONCAT('Only Confirmed orders can be allocated (current: ', v_status, ')');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;

    item_loop: LOOP
        SET v_item_id = NULL;
        SELECT OrderItemID, ProductID, Quantity
          INTO v_item_id, v_product_id, v_qty
          FROM OrderItems
         WHERE OrderID = p_order_id AND ProductID > v_last_pid
         ORDER BY ProductID
         LIMIT 1;
        IF v_item_id IS NULL THEN
            LEAVE item_loop;
        END IF;
        SET v_last_pid = v_product_id;

        -- *** ROW LOCK: concurrent allocations of this product must wait ***
        SELECT COALESCE(SUM(i.QuantityOnHand - i.QuantityReserved), 0)
          INTO v_total_av
          FROM Inventory i
          JOIN Warehouses w ON w.WarehouseID = i.WarehouseID AND w.IsActive = TRUE
         WHERE i.ProductID = v_product_id
         FOR UPDATE;

        IF v_total_av < v_qty THEN
            SET v_msg = CONCAT('BR-06: insufficient stock for ProductID ', v_product_id,
                               ' (requested ', v_qty, ', available ', v_total_av, ')');
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
        END IF;

        SET v_remaining = v_qty;
        WHILE v_remaining > 0 DO
            SELECT i.WarehouseID, i.QuantityOnHand - i.QuantityReserved
              INTO v_wh_id, v_wh_av
              FROM Inventory i
              JOIN Warehouses w ON w.WarehouseID = i.WarehouseID AND w.IsActive = TRUE
             WHERE i.ProductID = v_product_id
               AND i.QuantityOnHand - i.QuantityReserved > 0
             ORDER BY (i.QuantityOnHand - i.QuantityReserved) DESC, i.WarehouseID
             LIMIT 1;

            SET v_take = LEAST(v_wh_av, v_remaining);

            INSERT INTO OrderAllocations (OrderItemID, WarehouseID, AllocatedQuantity)
            VALUES (v_item_id, v_wh_id, v_take);

            UPDATE Inventory
               SET QuantityReserved = QuantityReserved + v_take
             WHERE ProductID = v_product_id AND WarehouseID = v_wh_id;

            SET v_remaining = v_remaining - v_take;
        END WHILE;
    END LOOP;

    UPDATE Orders SET Status = 'Allocated' WHERE OrderID = p_order_id;
    COMMIT;
END$$

-- ---------------------------------------------------------------------
-- sp_issue_invoice — GAPLESS sequential legal numbering
-- The counter row is locked (FOR UPDATE); the number is consumed only
-- if the invoice row is actually committed. Any failure -> ROLLBACK,
-- so the counter is not advanced and no number is skipped.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_issue_invoice(IN p_order_id INT)
BEGIN
    DECLARE v_status VARCHAR(20);
    DECLARE v_year   SMALLINT;
    DECLARE v_prefix VARCHAR(10);
    DECLARE v_next   INT;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT Status INTO v_status FROM Orders WHERE OrderID = p_order_id FOR UPDATE;
    IF v_status IS NULL OR v_status NOT IN ('Allocated','Processing','Shipped','Delivered') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Invoices can only be issued for allocated / processed / shipped / delivered orders';
    END IF;

    SET v_year = YEAR(CURRENT_DATE);
    INSERT IGNORE INTO DocumentSequences (SequenceName, FiscalYear, Prefix, NextValue)
    VALUES ('INVOICE', v_year, 'LGF', 1);

    SELECT Prefix, NextValue INTO v_prefix, v_next
      FROM DocumentSequences
     WHERE SequenceName = 'INVOICE' AND FiscalYear = v_year
     FOR UPDATE;

    INSERT INTO Invoices (InvoiceNo, FiscalYear, SequenceNo, OrderID)
    VALUES (CONCAT(v_prefix, v_year, LPAD(v_next, 6, '0')), v_year, v_next, p_order_id);

    UPDATE DocumentSequences
       SET NextValue = v_next + 1
     WHERE SequenceName = 'INVOICE' AND FiscalYear = v_year;

    COMMIT;
END$$

-- ---------------------------------------------------------------------
-- sp_anonymize_customer — KVKK "right to erasure" without breaking FKs
-- Personal fields are overwritten; CustomerID stays so orders/invoices
-- (10-year legal retention) keep their referential integrity.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_anonymize_customer(IN p_customer_id INT)
BEGIN
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;
    UPDATE Customers
       SET FullName   = 'Anonymized Customer',
           Email      = CONCAT('anon_', p_customer_id, '@deleted.invalid'),
           Phone      = NULL,
           NationalID = NULL,
           IsActive   = FALSE
     WHERE CustomerID = p_customer_id;
    IF ROW_COUNT() = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Customer not found';
    END IF;
    INSERT INTO AuditLog (TableName, RecordID, Action, Details, DbUser)
    VALUES ('Customers', p_customer_id, 'ANONYMIZE', 'KVKK erasure request', CURRENT_USER());
    COMMIT;
END$$

DELIMITER ;

-- =====================================================================
-- 6. STEVE CONGER VIEWS — derived values computed, never stored
-- =====================================================================

-- Available stock = OnHand - Reserved (replaces a static AvailableStock column)
CREATE VIEW vw_inventory_status AS
SELECT  i.InventoryID,
        p.ProductID, p.SKU, p.ProductName,
        w.WarehouseID, w.WarehouseName, w.City,
        i.QuantityOnHand,
        i.QuantityReserved,
        (i.QuantityOnHand - i.QuantityReserved)                     AS QuantityAvailable,
        CASE WHEN i.QuantityOnHand - i.QuantityReserved = 0  THEN 'OUT'
             WHEN i.QuantityOnHand - i.QuantityReserved < 10 THEN 'LOW'
             ELSE 'OK' END                                          AS StockLevel,
        i.UpdatedAt
FROM Inventory i
JOIN Products   p ON p.ProductID   = i.ProductID
JOIN Warehouses w ON w.WarehouseID = i.WarehouseID;

-- Order totals: subtotal, KDV and grand total (replaces TotalOrderAmount)
CREATE VIEW vw_order_totals AS
SELECT  o.OrderID,
        o.CustomerID,
        c.FullName                                                         AS CustomerName,
        o.OrderDate,
        o.Status,
        COUNT(oi.OrderItemID)                                              AS LineCount,
        COALESCE(SUM(oi.Quantity), 0)                                      AS TotalUnits,
        ROUND(COALESCE(SUM(oi.Quantity * oi.UnitPriceAtOrder), 0), 2)      AS Subtotal,
        ROUND(COALESCE(SUM(oi.Quantity * oi.UnitPriceAtOrder
                           * oi.VatRateAtOrder / 100), 0), 2)              AS VatAmount,
        ROUND(COALESCE(SUM(oi.Quantity * oi.UnitPriceAtOrder
                           * (1 + oi.VatRateAtOrder / 100)), 0), 2)        AS GrandTotal
FROM Orders o
JOIN Customers c       ON c.CustomerID = o.CustomerID
LEFT JOIN OrderItems oi ON oi.OrderID   = o.OrderID
GROUP BY o.OrderID, o.CustomerID, c.FullName, o.OrderDate, o.Status;

-- BR-07 monitor: requested vs allocated per order line
CREATE VIEW vw_order_fulfillment AS
SELECT  oi.OrderItemID, oi.OrderID, o.Status AS OrderStatus,
        p.SKU, p.ProductName,
        oi.Quantity                                   AS Requested,
        COALESCE(SUM(oa.AllocatedQuantity), 0)        AS Allocated,
        oi.Quantity - COALESCE(SUM(oa.AllocatedQuantity), 0) AS Unallocated,
        COUNT(oa.AllocationID)                        AS WarehousesUsed
FROM OrderItems oi
JOIN Orders   o ON o.OrderID   = oi.OrderID
JOIN Products p ON p.ProductID = oi.ProductID
LEFT JOIN OrderAllocations oa ON oa.OrderItemID = oi.OrderItemID
GROUP BY oi.OrderItemID, oi.OrderID, o.Status, p.SKU, p.ProductName, oi.Quantity;

-- KVKK masking: the application and reports read THIS, not Customers
CREATE VIEW vw_customers_masked AS
SELECT  CustomerID,
        CONCAT(LEFT(SUBSTRING_INDEX(FullName, ' ', 1), 2), '*** ',
               LEFT(SUBSTRING_INDEX(FullName, ' ', -1), 2), '***')                   AS FullNameMasked,
        CONCAT(LEFT(Email, 2), '****', SUBSTRING(Email, LOCATE('@', Email)))         AS EmailMasked,
        CASE WHEN Phone IS NULL THEN NULL
             ELSE CONCAT(LEFT(Phone, 4), ' *** ** ', RIGHT(Phone, 2)) END            AS PhoneMasked,
        CASE WHEN NationalID IS NULL THEN NULL
             ELSE CONCAT(REPEAT('*', 9), RIGHT(NationalID, 2)) END                   AS NationalIDMasked,
        IsActive,
        CreatedAt
FROM Customers;

-- Invoice register with computed amounts (legal ledger)
CREATE VIEW vw_invoice_register AS
SELECT  inv.InvoiceID, inv.InvoiceNo, inv.FiscalYear, inv.SequenceNo,
        inv.IssuedAt, inv.Status AS InvoiceStatus,
        t.OrderID, t.CustomerID, t.Subtotal, t.VatAmount, t.GrandTotal
FROM Invoices inv
JOIN vw_order_totals t ON t.OrderID = inv.OrderID;

-- Monthly sales KPI for the dashboard (cancelled orders excluded)
CREATE VIEW vw_sales_monthly AS
SELECT  DATE_FORMAT(OrderDate, '%Y-%m')  AS SalesMonth,
        COUNT(*)                         AS OrderCount,
        SUM(Subtotal)                    AS NetRevenue,
        SUM(VatAmount)                   AS VatCollected,
        SUM(GrandTotal)                  AS GrossRevenue,
        ROUND(AVG(GrandTotal), 2)        AS AvgOrderValue
FROM vw_order_totals
WHERE Status <> 'Cancelled'
GROUP BY DATE_FORMAT(OrderDate, '%Y-%m');

-- =====================================================================
-- END OF 01_schema_ddl.sql
-- =====================================================================
