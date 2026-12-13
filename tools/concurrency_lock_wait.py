import threading, time, mysql.connector
import os
cfg = dict(host="127.0.0.1", user=os.getenv("DB_USER", "root"), password=os.getenv("DB_PASSWORD", ""), database="logiflow", autocommit=True)
m = mysql.connector.connect(**cfg); mc = m.cursor()
mc.execute("UPDATE Orders o JOIN OrderItems oi USING(OrderID) SET o.Status='Cancelled' WHERE oi.ProductID=26 AND o.Status IN ('Pending','Confirmed','Allocated')")
mc.execute("SELECT QuantityOnHand, QuantityReserved FROM Inventory WHERE ProductID=26"); print("start", mc.fetchall())
SEL = "SELECT QuantityOnHand-QuantityReserved FROM Inventory WHERE ProductID=26 AND WarehouseID=1 FOR UPDATE"
UPD = "UPDATE Inventory SET QuantityReserved=QuantityReserved+1 WHERE ProductID=26 AND WarehouseID=1 AND QuantityOnHand-QuantityReserved>=1"
def A():
    c = mysql.connector.connect(**cfg); k = c.cursor(); k.execute("START TRANSACTION"); k.execute(SEL); print("A sees available", k.fetchone())
    k.execute(UPD); print("A rows", k.rowcount); time.sleep(2); k.execute("COMMIT"); print("A committed")
def B():
    time.sleep(0.3); c = mysql.connector.connect(**cfg); k = c.cursor(); k.execute("START TRANSACTION"); t=time.time()
    k.execute(SEL); print(f"B waited {time.time()-t:.2f}s, sees available", k.fetchone())
    k.execute(UPD); print("B rows", k.rowcount); k.execute("ROLLBACK")
ta, tb = threading.Thread(target=A), threading.Thread(target=B); ta.start(); tb.start(); ta.join(); tb.join()
mc.execute("UPDATE Inventory SET QuantityReserved=0 WHERE ProductID=26"); print("reset done")
