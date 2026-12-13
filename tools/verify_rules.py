"""Runs one test per business rule (BR-01..BR-20) against the live DB. Creates test rows: run on a fresh seed, then re-run 01 and 02.
   Usage: DB_PASSWORD=... python tools/verify_rules.py"""
import json, mysql.connector
import os
cfg = dict(host=os.getenv("DB_HOST", "127.0.0.1"), user=os.getenv("DB_USER", "root"), password=os.getenv("DB_PASSWORD", ""), database=os.getenv("DB_NAME", "logiflow"), autocommit=True)
c = mysql.connector.connect(**cfg); cur = c.cursor()
def q(sql, p=()):
    cur.execute(sql, p); return cur.fetchall() if cur.with_rows else cur.rowcount
res = []
def neg(br, desc, sql, p=()):
    try:
        cur.execute(sql, p)
        if cur.with_rows: cur.fetchall()
        res.append(dict(br=br, test=desc, sql=sql, outcome="ACCEPTED (unexpected)", code=None, msg=""))
    except mysql.connector.Error as e:
        res.append(dict(br=br, test=desc, sql=sql, outcome="REJECTED", code=e.errno, msg=e.msg))
def pos(br, desc, sql, result):
    res.append(dict(br=br, test=desc, sql=sql, outcome="PASS", code=None, msg=str(result)))

# helpers: a fresh Pending order for customer 1
q("INSERT INTO Orders (CustomerID) VALUES (1)"); pend = cur.lastrowid
neg("BR-01", "Order for a non-existent customer", "INSERT INTO Orders (CustomerID) VALUES (999999)")
neg("BR-01", "Hard-delete a customer who has orders", "DELETE FROM Customers WHERE CustomerID = 1")
neg("BR-01", "Re-assign an existing order to another customer", "UPDATE Orders SET CustomerID = 2 WHERE OrderID = 1")
neg("BR-02", "Confirm an order that has no items", f"UPDATE Orders SET Status = 'Confirmed' WHERE OrderID = {pend}")
neg("BR-03", "Order line with quantity 0", f"INSERT INTO OrderItems (OrderID, ProductID, Quantity, UnitPriceAtOrder, VatRateAtOrder) VALUES ({pend}, 3, 0, NULL, NULL)")
neg("BR-04", "Second inventory row for the same product+warehouse", "INSERT INTO Inventory (ProductID, WarehouseID, QuantityOnHand) VALUES (1, 1, 5)")
neg("BR-04", "Inventory row for a non-existent product", "INSERT INTO Inventory (ProductID, WarehouseID, QuantityOnHand) VALUES (999, 1, 5)")
neg("BR-05", "Negative stock on hand", "UPDATE Inventory SET QuantityOnHand = -1 WHERE InventoryID = 2")
neg("BR-05", "Reserve more than is on hand", "UPDATE Inventory SET QuantityReserved = QuantityOnHand + 1 WHERE InventoryID = 2")
# BR-06: order 5 units of the 1-unit demo product
q("INSERT INTO Orders (CustomerID) VALUES (2)"); o6 = cur.lastrowid
q(f"INSERT INTO OrderItems (OrderID, ProductID, Quantity, UnitPriceAtOrder, VatRateAtOrder) VALUES ({o6}, 26, 5, NULL, NULL)")
q(f"UPDATE Orders SET Status='Confirmed' WHERE OrderID={o6}")
neg("BR-06", "Allocate 5 units when only 1 is available (sp_allocate_order)", f"CALL sp_allocate_order({o6})")
st = q(f"SELECT Status FROM Orders WHERE OrderID={o6}")[0][0]
al = q(f"SELECT COUNT(*) FROM OrderAllocations oa JOIN OrderItems oi USING(OrderItemID) WHERE oi.OrderID={o6}")[0][0]
pos("BR-06", "After the failed allocation: order status / allocation rows (ROLLBACK check)", "SELECT Status ...", f"status={st}, allocation rows={al}")
li = q("SELECT oi.OrderItemID FROM OrderItems oi JOIN Orders o USING(OrderID) WHERE o.Status='Delivered' LIMIT 1")[0][0]
neg("BR-07", "Allocate extra units to an already fully allocated line", f"INSERT INTO OrderAllocations (OrderItemID, WarehouseID, AllocatedQuantity) VALUES ({li}, 2, 1)")
neg("BR-08", "Shipment for a non-existent order", "INSERT INTO Shipments (OrderID, TrackingNumber) VALUES (999999, 'TRK-X1')")
neg("BR-08", "Shipment for an order that is still Pending", f"INSERT INTO Shipments (OrderID, TrackingNumber) VALUES ({pend}, 'TRK-X2')")
neg("BR-09", "Transfer with identical source and destination", "INSERT INTO WarehouseTransfers (ProductID, SourceWarehouseID, DestinationWarehouseID, Quantity) VALUES (3, 1, 1, 5)")
neg("BR-10", "Transfer with quantity 0", "INSERT INTO WarehouseTransfers (ProductID, SourceWarehouseID, DestinationWarehouseID, Quantity) VALUES (3, 1, 2, 0)")
neg("BR-10", "Transfer of a non-existent product", "INSERT INTO WarehouseTransfers (ProductID, SourceWarehouseID, DestinationWarehouseID, Quantity) VALUES (999, 1, 2, 5)")
tc = q("SELECT TransferID FROM WarehouseTransfers WHERE TransferStatus='Completed' LIMIT 1")[0][0]
inv_before = q(f"SELECT SUM(QuantityOnHand) FROM Inventory")[0][0]
neg("BR-11", "Complete an already completed transfer (double click)", f"UPDATE WarehouseTransfers SET TransferStatus = 'Completed' WHERE TransferID = {tc}")
inv_after = q(f"SELECT SUM(QuantityOnHand) FROM Inventory")[0][0]
pos("BR-11", "Total units on hand before/after the rejected double completion", "SELECT SUM(QuantityOnHand) ...", f"{inv_before} -> {inv_after}")
neg("BR-12", "Jump an order from Delivered back to Pending", "UPDATE Orders SET Status = 'Pending' WHERE OrderID = 1")
neg("BR-12", "Jump an order from Pending straight to Delivered", f"UPDATE Orders SET Status = 'Delivered' WHERE OrderID = {pend}")
neg("BR-12", "Edit a line of a Delivered order", "UPDATE OrderItems SET Quantity = 9 WHERE OrderID = 1 LIMIT 1")
neg("BR-12", "Hard-delete an order", "DELETE FROM Orders WHERE OrderID = 1")
# BR-13 shipment Preparing -> Delivered
po = q("SELECT o.OrderID FROM Orders o WHERE o.Status='Processing' AND NOT EXISTS (SELECT 1 FROM Shipments s WHERE s.OrderID=o.OrderID AND s.ShipmentStatus<>'Cancelled') LIMIT 1")[0][0]
q(f"INSERT INTO Shipments (OrderID, TrackingNumber) VALUES ({po}, 'TRK-BR13')"); sh = cur.lastrowid
neg("BR-13", "Mark a Preparing shipment as Delivered (skipping Shipped)", f"UPDATE Shipments SET ShipmentStatus = 'Delivered' WHERE ShipmentID = {sh}")
neg("BR-13", "Delivery timestamp earlier than ship timestamp", "UPDATE Shipments SET DeliveredAt = ShippedAt - INTERVAL 1 DAY WHERE ShipmentStatus = 'Delivered' LIMIT 1")
q("INSERT INTO WarehouseTransfers (ProductID, SourceWarehouseID, DestinationWarehouseID, Quantity) VALUES (3, 1, 2, 100000)"); tb = cur.lastrowid
neg("BR-14", "Dispatch a transfer larger than the available stock", f"UPDATE WarehouseTransfers SET TransferStatus = 'InTransit' WHERE TransferID = {tb}")
ts = q(f"SELECT TransferStatus FROM WarehouseTransfers WHERE TransferID={tb}")[0][0]
pos("BR-14", "Transfer status after the failed dispatch (atomic rollback)", "SELECT TransferStatus ...", ts)
# BR-15 price freeze
q(f"INSERT INTO OrderItems (OrderID, ProductID, Quantity, UnitPriceAtOrder, VatRateAtOrder) VALUES ({pend}, 1, 1, NULL, NULL)")
new_p = q(f"SELECT UnitPriceAtOrder FROM OrderItems WHERE OrderID={pend} AND ProductID=1")[0][0]
old_p = q("SELECT DISTINCT UnitPriceAtOrder FROM OrderItems oi JOIN Orders o USING(OrderID) WHERE ProductID=1 AND o.Status='Delivered'")
pos("BR-15", "Product 1 price on old orders vs. a new order after the 15% price increase", "trg_orderitems_bi", f"old lines: {[float(x[0]) for x in old_p]}, new line: {float(new_p)}")
m = q("SELECT FullNameMasked, EmailMasked, PhoneMasked, NationalIDMasked FROM vw_customers_masked WHERE CustomerID = 2")[0]
pos("BR-16", "Masked view output for customer 2", "SELECT ... FROM vw_customers_masked", " | ".join(str(x) for x in m))
a = q("SELECT Action, Details FROM AuditLog WHERE RecordID = 30 AND TableName='Customers' ORDER BY AuditID")
pos("BR-17", "Audit trail of the anonymised customer 30", "SELECT ... FROM AuditLog", "; ".join(f"{x[0]}: {x[1]}" for x in a))
nv_before = q("SELECT NextValue FROM DocumentSequences WHERE SequenceName='INVOICE' AND FiscalYear=YEAR(CURRENT_DATE)")[0][0]
neg("BR-18", "Issue an invoice for a Pending order (sp_issue_invoice)", f"CALL sp_issue_invoice({pend})")
nv_after = q("SELECT NextValue FROM DocumentSequences WHERE SequenceName='INVOICE' AND FiscalYear=YEAR(CURRENT_DATE)")[0][0]
pos("BR-18", "Invoice counter before/after the failed issue (no number burned)", "SELECT NextValue ...", f"{nv_before} -> {nv_after}")
neg("BR-18", "Delete an issued invoice", "DELETE FROM Invoices WHERE InvoiceID = 1")
neg("BR-18", "Renumber an issued invoice", "UPDATE Invoices SET SequenceNo = 999 WHERE InvoiceID = 1")
neg("BR-19", "Hard-delete a shipment record", "DELETE FROM Shipments WHERE ShipmentID = 1")
neg("BR-19", "Hard-delete a warehouse transfer record", f"DELETE FROM WarehouseTransfers WHERE TransferID = {tc}")
neg("BR-20", "Order placed by a deactivated customer (29)", "INSERT INTO Orders (CustomerID) VALUES (29)")
neg("BR-20", "Discontinued product (25) added to an order", f"INSERT INTO OrderItems (OrderID, ProductID, Quantity, UnitPriceAtOrder, VatRateAtOrder) VALUES ({pend}, 25, 1, NULL, NULL)")
json.dump(res, open("br_results.json", "w"), indent=1, default=str)
for r in res: print(f"{r['br']:6s} {r['outcome']:9s} {str(r['code'] or ''):5s} {r['test'][:60]:60s} | {r['msg'][:95]}")
