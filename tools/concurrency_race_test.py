import threading, mysql.connector, time
import os
cfg = dict(host="127.0.0.1", user=os.getenv("DB_USER", "root"), password=os.getenv("DB_PASSWORD", ""), database="logiflow")
c = mysql.connector.connect(**cfg, autocommit=True); cur = c.cursor()
cur.execute("UPDATE Orders o JOIN OrderItems oi USING(OrderID) SET o.Status='Cancelled' WHERE oi.ProductID=26 AND o.Status IN ('Pending','Confirmed','Allocated')")
ids = []
for cust in (3, 4):
    cur.execute("INSERT INTO Orders (CustomerID) VALUES (%s)", (cust,)); oid = cur.lastrowid
    cur.execute("INSERT INTO OrderItems (OrderID, ProductID, Quantity, UnitPriceAtOrder, VatRateAtOrder) VALUES (%s, 26, 1, NULL, NULL)", (oid,))
    cur.execute("UPDATE Orders SET Status='Confirmed' WHERE OrderID=%s", (oid,)); ids.append(oid)
c.commit()
cur.execute("SELECT UnitPriceAtOrder, VatRateAtOrder FROM OrderItems WHERE OrderID=%s", (ids[0],)); print("trigger-filled price/vat:", cur.fetchone())
res = {}
barrier = threading.Barrier(2)
def run(oid):
    cn = mysql.connector.connect(**cfg, autocommit=True); cu = cn.cursor()
    barrier.wait()
    t = time.time()
    try:
        cu.callproc("sp_allocate_order", (oid,)); res[oid] = f"OK ({time.time()-t:.3f}s)"
    except mysql.connector.Error as e:
        res[oid] = f"ERR {e.errno}: {e.msg}"
    cn.close()
th = [threading.Thread(target=run, args=(o,)) for o in ids]
[t.start() for t in th]; [t.join() for t in th]
print(res)
cur.execute("SELECT QuantityOnHand, QuantityReserved FROM Inventory WHERE ProductID=26"); print("inventory:", cur.fetchall())
cur.execute("SELECT OrderID, Status FROM Orders WHERE OrderID IN (%s,%s)" % tuple(ids)); print(cur.fetchall())
cur.execute("SELECT COUNT(*) FROM OrderAllocations oa JOIN OrderItems oi USING(OrderItemID) WHERE oi.OrderID IN (%s,%s)" % tuple(ids)); print("allocation rows:", cur.fetchone())
