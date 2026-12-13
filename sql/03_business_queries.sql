-- =====================================================================
--  LogiFlow — 03_business_queries.sql
--  Part A: Advanced analytics (JOINs, aggregates, window functions, CTEs)
--  Part B: Integrity / compliance audits
--  Part C: Concurrency control — SELECT ... FOR UPDATE (InnoDB)
--  Run AFTER 01_schema_ddl.sql and 02_data_seed.sql.
--  Each query can be executed on its own (Ctrl+Enter in Workbench).
-- =====================================================================
USE logiflow;
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;

-- =====================================================================
-- PART A — ADVANCED ANALYTICS
-- =====================================================================

-- ---------------------------------------------------------------------
-- Q1. Monthly revenue with running total and month-over-month growth
--     Techniques: view reuse, window SUM() OVER, LAG()
--     Business value: is the business growing? (BO dashboard KPI)
-- ---------------------------------------------------------------------
SELECT  SalesMonth,
        OrderCount,
        GrossRevenue,
        SUM(GrossRevenue) OVER (ORDER BY SalesMonth)                     AS RunningRevenue,
        LAG(GrossRevenue) OVER (ORDER BY SalesMonth)                     AS PrevMonthRevenue,
        ROUND(100 * (GrossRevenue - LAG(GrossRevenue) OVER (ORDER BY SalesMonth))
              / LAG(GrossRevenue) OVER (ORDER BY SalesMonth), 1)          AS MoMGrowthPct
FROM vw_sales_monthly
ORDER BY SalesMonth;

-- ---------------------------------------------------------------------
-- Q2. Customer value segmentation (RFM-style)
--     Techniques: CTE, LEFT JOIN, RANK(), NTILE(), DATEDIFF
--     Business value: who are the VIP customers, who is churning?
--     Uses the MASKED view -> analytics never expose raw PII (KVKK)
-- ---------------------------------------------------------------------
WITH customer_stats AS (
    SELECT  t.CustomerID,
            COUNT(*)                         AS Orders,
            SUM(t.GrandTotal)                AS LifetimeValue,
            MAX(t.OrderDate)                 AS LastOrder
    FROM vw_order_totals t
    WHERE t.Status <> 'Cancelled'
    GROUP BY t.CustomerID
)
SELECT  m.CustomerID,
        m.FullNameMasked,
        cs.Orders,
        cs.LifetimeValue,
        DATEDIFF('2026-12-14', cs.LastOrder)                        AS DaysSinceLastOrder,
        RANK()  OVER (ORDER BY cs.LifetimeValue DESC)               AS ValueRank,
        CASE NTILE(4) OVER (ORDER BY cs.LifetimeValue DESC)
             WHEN 1 THEN 'VIP' WHEN 2 THEN 'Loyal'
             WHEN 3 THEN 'Regular' ELSE 'Low' END                   AS Segment
FROM customer_stats cs
JOIN vw_customers_masked m ON m.CustomerID = cs.CustomerID
ORDER BY ValueRank;

-- ---------------------------------------------------------------------
-- Q3. Top-3 best-selling products per month
--     Techniques: CTE + ROW_NUMBER() OVER (PARTITION BY ...)
--     Business value: seasonal demand -> which stock to push where
-- ---------------------------------------------------------------------
WITH monthly_product AS (
    SELECT  DATE_FORMAT(o.OrderDate, '%Y-%m')               AS SalesMonth,
            p.ProductName,
            SUM(oi.Quantity)                                AS UnitsSold,
            SUM(oi.Quantity * oi.UnitPriceAtOrder)          AS NetSales
    FROM Orders o
    JOIN OrderItems oi ON oi.OrderID = o.OrderID
    JOIN Products  p  ON p.ProductID = oi.ProductID
    WHERE o.Status <> 'Cancelled'
    GROUP BY SalesMonth, p.ProductName
),
ranked AS (
    SELECT  mp.*,
            ROW_NUMBER() OVER (PARTITION BY SalesMonth
                               ORDER BY UnitsSold DESC, NetSales DESC) AS rn
    FROM monthly_product mp
)
SELECT SalesMonth, rn AS `Rank`, ProductName, UnitsSold, NetSales
FROM ranked
WHERE rn <= 3
ORDER BY SalesMonth, rn;

-- ---------------------------------------------------------------------
-- Q4. Warehouse performance: units shipped, revenue share, split ratio
--     Techniques: multi-table JOIN, conditional aggregation,
--                 window SUM() OVER () for share-of-total
--     Business value: which hub carries the network?
-- ---------------------------------------------------------------------
SELECT  w.WarehouseName,
        w.City,
        COUNT(DISTINCT oi.OrderID)                                       AS OrdersServed,
        SUM(oa.AllocatedQuantity)                                        AS UnitsAllocated,
        ROUND(SUM(oa.AllocatedQuantity * oi.UnitPriceAtOrder), 2)        AS NetRevenue,
        ROUND(100 * SUM(oa.AllocatedQuantity * oi.UnitPriceAtOrder)
              / SUM(SUM(oa.AllocatedQuantity * oi.UnitPriceAtOrder)) OVER (), 1) AS RevenueSharePct
FROM OrderAllocations oa
JOIN OrderItems oi ON oi.OrderItemID = oa.OrderItemID
JOIN Orders     o  ON o.OrderID      = oi.OrderID
JOIN Warehouses w  ON w.WarehouseID  = oa.WarehouseID
WHERE o.Status <> 'Cancelled'
GROUP BY w.WarehouseID, w.WarehouseName, w.City
ORDER BY NetRevenue DESC;

-- ---------------------------------------------------------------------
-- Q5. Smart reorder report: days of stock left per product
--     Techniques: two CTEs, LEFT JOIN, NULLIF, CASE
--     Logic: daily demand = units sold in the last 90 days / 90
--            days of cover = available stock / daily demand
-- ---------------------------------------------------------------------
WITH demand AS (
    SELECT  oi.ProductID,
            SUM(oi.Quantity) / 90.0 AS DailyDemand
    FROM OrderItems oi
    JOIN Orders o ON o.OrderID = oi.OrderID
    WHERE o.Status <> 'Cancelled'
      AND o.OrderDate >= '2026-12-14' - INTERVAL 90 DAY
    GROUP BY oi.ProductID
),
stock AS (
    SELECT ProductID, SUM(QuantityAvailable) AS Available
    FROM vw_inventory_status
    GROUP BY ProductID
)
SELECT  p.SKU, p.ProductName,
        s.Available,
        ROUND(COALESCE(d.DailyDemand, 0), 3)                       AS DailyDemand,
        ROUND(s.Available / NULLIF(d.DailyDemand, 0), 0)           AS DaysOfCover,
        CASE WHEN d.DailyDemand IS NULL                     THEN 'NO RECENT DEMAND'
             WHEN s.Available / d.DailyDemand < 30          THEN 'REORDER NOW'
             WHEN s.Available / d.DailyDemand < 60          THEN 'WATCH'
             ELSE 'HEALTHY' END                                    AS Recommendation
FROM Products p
JOIN stock s       ON s.ProductID = p.ProductID
LEFT JOIN demand d ON d.ProductID = p.ProductID
WHERE p.IsActive = TRUE
ORDER BY (d.DailyDemand IS NULL), DaysOfCover;

-- ---------------------------------------------------------------------
-- Q6. Split-fulfilment analysis (the platform's differentiator, BR-07)
--     Techniques: nested aggregation in CTE, GROUP_CONCAT
--     Shows order lines that were served from more than one warehouse
-- ---------------------------------------------------------------------
WITH line_split AS (
    SELECT  oi.OrderID, oi.OrderItemID, p.ProductName, oi.Quantity,
            COUNT(oa.AllocationID)                                       AS Warehouses,
            GROUP_CONCAT(CONCAT(w.City, ':', oa.AllocatedQuantity)
                         ORDER BY oa.AllocatedQuantity DESC SEPARATOR ' + ') AS Breakdown
    FROM OrderItems oi
    JOIN Products p          ON p.ProductID    = oi.ProductID
    JOIN OrderAllocations oa ON oa.OrderItemID = oi.OrderItemID
    JOIN Warehouses w        ON w.WarehouseID  = oa.WarehouseID
    GROUP BY oi.OrderID, oi.OrderItemID, p.ProductName, oi.Quantity
)
SELECT *,
       ROUND(100 * SUM(Warehouses > 1) OVER () / COUNT(*) OVER (), 1) AS PctLinesSplitOverall
FROM line_split
ORDER BY Warehouses DESC, OrderID
LIMIT 15;

-- ---------------------------------------------------------------------
-- Q7. Carrier delivery performance
--     Techniques: TIMESTAMPDIFF, AVG/MIN/MAX, DENSE_RANK()
-- ---------------------------------------------------------------------
SELECT  Carrier,
        COUNT(*)                                                       AS Delivered,
        ROUND(AVG(TIMESTAMPDIFF(HOUR, ShippedAt, DeliveredAt)), 1)     AS AvgHours,
        MIN(TIMESTAMPDIFF(HOUR, ShippedAt, DeliveredAt))               AS FastestHours,
        MAX(TIMESTAMPDIFF(HOUR, ShippedAt, DeliveredAt))               AS SlowestHours,
        DENSE_RANK() OVER (ORDER BY AVG(TIMESTAMPDIFF(HOUR, ShippedAt, DeliveredAt))) AS SpeedRank
FROM Shipments
WHERE ShipmentStatus = 'Delivered'
GROUP BY Carrier
ORDER BY SpeedRank;

-- ---------------------------------------------------------------------
-- Q8. Inter-warehouse flow: net stock movement per warehouse
--     Techniques: UNION ALL inside a CTE, signed aggregation
-- ---------------------------------------------------------------------
WITH moves AS (
    SELECT SourceWarehouseID AS WarehouseID, -Quantity AS Delta
      FROM WarehouseTransfers WHERE TransferStatus IN ('InTransit','Completed')
    UNION ALL
    SELECT DestinationWarehouseID, Quantity
      FROM WarehouseTransfers WHERE TransferStatus = 'Completed'
)
SELECT  w.WarehouseName,
        SUM(CASE WHEN m.Delta < 0 THEN -m.Delta ELSE 0 END) AS UnitsSentOut,
        SUM(CASE WHEN m.Delta > 0 THEN  m.Delta ELSE 0 END) AS UnitsReceived,
        SUM(m.Delta)                                        AS NetFlow
FROM moves m
JOIN Warehouses w ON w.WarehouseID = m.WarehouseID
GROUP BY w.WarehouseID, w.WarehouseName
ORDER BY NetFlow DESC;

-- =====================================================================
-- PART B — INTEGRITY & COMPLIANCE AUDITS  (all should look "clean")
-- =====================================================================

-- B1. Gapless invoice numbering audit (expect ZERO rows)
WITH seq AS (
    SELECT FiscalYear, SequenceNo,
           LAG(SequenceNo) OVER (PARTITION BY FiscalYear ORDER BY SequenceNo) AS PrevNo
    FROM Invoices
)
SELECT FiscalYear, PrevNo AS GapAfter, SequenceNo AS NextFound
FROM seq
WHERE PrevNo IS NOT NULL AND SequenceNo <> PrevNo + 1;

-- B2. Invoice register summary (first/last number, count must be equal to range)
SELECT FiscalYear,
       MIN(InvoiceNo) AS FirstNo, MAX(InvoiceNo) AS LastNo,
       COUNT(*) AS Issued, MAX(SequenceNo) - MIN(SequenceNo) + 1 AS ExpectedCount,
       SUM(GrandTotal) AS TotalInvoiced
FROM vw_invoice_register
GROUP BY FiscalYear;

-- B3. Reserved stock must equal open allocations (expect ZERO rows)
SELECT i.ProductID, i.WarehouseID, i.QuantityReserved,
       COALESCE(a.OpenAllocated, 0) AS OpenAllocated
FROM Inventory i
LEFT JOIN (
    SELECT oi.ProductID, oa.WarehouseID, SUM(oa.AllocatedQuantity) AS OpenAllocated
    FROM OrderAllocations oa
    JOIN OrderItems oi ON oi.OrderItemID = oa.OrderItemID
    JOIN Orders o      ON o.OrderID      = oi.OrderID
    WHERE o.Status IN ('Allocated','Processing')
    GROUP BY oi.ProductID, oa.WarehouseID
) a ON a.ProductID = i.ProductID AND a.WarehouseID = i.WarehouseID
WHERE i.QuantityReserved <> COALESCE(a.OpenAllocated, 0);

-- B4. Historical price protection: lines sold before the price increase
SELECT oi.OrderID, p.ProductName, oi.UnitPriceAtOrder, p.UnitPrice AS CurrentPrice,
       ROUND(p.UnitPrice - oi.UnitPriceAtOrder, 2) AS Difference
FROM OrderItems oi
JOIN Products p ON p.ProductID = oi.ProductID
WHERE oi.UnitPriceAtOrder <> p.UnitPrice
ORDER BY oi.OrderID
LIMIT 10;

-- B5. KVKK audit trail: who touched personal data and when
SELECT AuditID, TableName, RecordID, Action, Details, DbUser, ChangedAt
FROM AuditLog
WHERE Action <> 'INSERT'
ORDER BY ChangedAt DESC;

-- =====================================================================
-- PART C — CONCURRENCY & RACE-CONDITION CONTROL (InnoDB row locks)
-- =====================================================================
-- Product 26 'LGF-DEMO-01' has exactly ONE unit, in warehouse 1.
-- Two customers try to reserve it at the same time.
--
-- HOW TO DEMO IN WORKBENCH: open TWO query tabs (= two connections).
--   Tab A: run C1 step by step, STOP before COMMIT.
--   Tab B: run C2 -> its SELECT ... FOR UPDATE HANGS (lock wait).
--   Tab A: run COMMIT -> Tab B wakes up, sees Available = 0,
--          its UPDATE affects 0 rows -> ROLLBACK. No overselling.
-- ---------------------------------------------------------------------

-- C0. Check / reset the demo row
SELECT * FROM vw_inventory_status WHERE ProductID = 26;
-- UPDATE Inventory SET QuantityReserved = 0 WHERE ProductID = 26;   -- reset after demo

-- C1. --------- TAB A ---------
START TRANSACTION;
SELECT QuantityOnHand, QuantityReserved,
       QuantityOnHand - QuantityReserved AS Available
FROM Inventory
WHERE ProductID = 26 AND WarehouseID = 1
FOR UPDATE;                                   -- exclusive row lock acquired

UPDATE Inventory
   SET QuantityReserved = QuantityReserved + 1
 WHERE ProductID = 26 AND WarehouseID = 1
   AND QuantityOnHand - QuantityReserved >= 1;  -- 1 row affected
SELECT ROW_COUNT() AS RowsReserved;
-- >>> now switch to Tab B and run C2, then come back:
COMMIT;

-- C2. --------- TAB B ---------
START TRANSACTION;
SELECT QuantityOnHand, QuantityReserved,
       QuantityOnHand - QuantityReserved AS Available
FROM Inventory
WHERE ProductID = 26 AND WarehouseID = 1
FOR UPDATE;                                   -- WAITS here until Tab A commits
UPDATE Inventory
   SET QuantityReserved = QuantityReserved + 1
 WHERE ProductID = 26 AND WarehouseID = 1
   AND QuantityOnHand - QuantityReserved >= 1;  -- 0 rows affected
SELECT ROW_COUNT() AS RowsReserved;            -- 0 -> application must ROLLBACK
ROLLBACK;

-- C3. Same protection packaged in a stored procedure.
--     sp_allocate_order locks all Inventory rows of each product
--     (FOR UPDATE), checks availability, splits across warehouses and
--     COMMITs — or ROLLBACKs everything with error 1644 (SQLSTATE 45000).
--     Example: allocate the oldest Confirmed order
SELECT OrderID, Status FROM Orders WHERE Status = 'Confirmed' ORDER BY OrderID;
-- CALL sp_allocate_order(<OrderID from above>);
--   -> either 'Allocated', or "BR-06: insufficient stock for ProductID ..."

-- C4. Reset the demo row so the script can be re-run cleanly
UPDATE Inventory SET QuantityReserved = 0 WHERE ProductID = 26 AND WarehouseID = 1;
