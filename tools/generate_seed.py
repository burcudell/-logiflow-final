"""
Generates sql/02_data_seed.sql deterministically (random.seed(2026)).

Why a generator instead of hand-written INSERTs?
Orders are pushed through the REAL lifecycle (Pending -> Confirmed ->
CALL sp_allocate_order -> Processing -> Shipment -> Shipped -> Delivered),
so every trigger and procedure is exercised and the Inventory counters
(QuantityOnHand / QuantityReserved) end up mathematically consistent.
The script simulates the same greedy allocation algorithm in Python so
it only emits transfers that the database will accept.

Usage:  python3 tools/generate_seed.py   (writes sql/02_data_seed.sql)
"""
import random
from datetime import datetime, timedelta
from pathlib import Path

random.seed(2026)
OUT = Path(__file__).resolve().parent.parent / "sql" / "02_data_seed.sql"

lines = []
def emit(s=""):
    lines.append(s)

def q(s):
    return "NULL" if s is None else "'" + str(s).replace("'", "''") + "'"

def ts(d):
    return "'" + d.strftime("%Y-%m-%d %H:%M:%S") + "'"

# ---------------------------------------------------------------- warehouses
warehouses = [
    (1, "Istanbul Tuzla Hub",     "İstanbul", "Aydınlı Mah. Lojistik Cad. No:12, Tuzla", True),
    (2, "Ankara Sincan DC",       "Ankara",   "Sincan OSB 8. Cad. No:4, Sincan",          True),
    (3, "Izmir Kemalpasa DC",     "İzmir",    "Kemalpaşa OSB 12. Sok. No:7",              True),
    (4, "Bursa Nilufer Depot",    "Bursa",    "Nilüfer OSB Mavi Cad. No:21",              True),
    (5, "Antalya Dosemealti Depot","Antalya", "Döşemealtı OSB 3. Cad. No:9",              True),
    (6, "Kocaeli Gebze (Closed)", "Kocaeli",  "Gebze OSB 1600. Sok. No:3",                False),
]

# ---------------------------------------------------------------- products
# (sku, name, description, price, vat)
products = [
    ("LGF-EL-001", "Bluetooth Kulaklık X200",       "Kablosuz, ANC, 30 saat pil",      1299.90, 20),
    ("LGF-EL-002", "Akıllı Saat Pro S3",            "GPS, nabız ve uyku takibi",       3499.00, 20),
    ("LGF-EL-003", "Powerbank 20000 mAh",           "PD 65W hızlı şarj",                899.50, 20),
    ("LGF-EL-004", "USB-C Hub 7in1",                "HDMI 4K, SD kart, 100W PD",        749.90, 20),
    ("LGF-EL-005", "Mekanik Klavye K87",            "Red switch, RGB",                 1849.00, 20),
    ("LGF-EL-006", "Kablosuz Mouse M520",           "Sessiz tık, 2.4GHz + BT",          459.90, 20),
    ("LGF-EL-007", "27\" IPS Monitör",              "QHD 165Hz",                       7999.00, 20),
    ("LGF-EL-008", "Webcam 1080p",                  "Otomatik odak, çift mikrofon",    1149.00, 20),
    ("LGF-HM-001", "Çelik Termos 750 ml",           "24 saat sıcak tutar",              549.00, 20),
    ("LGF-HM-002", "Filtre Kahve Makinesi",         "1.25 L, zamanlayıcılı",           1999.00, 20),
    ("LGF-HM-003", "Döküm Tava 28 cm",              "Emaye kaplama",                   1399.00, 20),
    ("LGF-HM-004", "Pamuk Nevresim Takımı",         "Çift kişilik, ranforce",          1299.00, 10),
    ("LGF-HM-005", "Robot Süpürge R7",              "Lidar navigasyon",               12999.00, 20),
    ("LGF-HM-006", "Hava Fritözü 5.5 L",            "Dijital panel, 8 program",        3299.00, 20),
    ("LGF-SP-001", "Yoga Matı 6 mm",                "Kaymaz TPE",                       449.00, 20),
    ("LGF-SP-002", "Ayarlanabilir Dambıl 24 kg",    "Çift, hızlı ağırlık ayarı",       5499.00, 20),
    ("LGF-SP-003", "Koşu Ayakkabısı Run 3",         "Unisex, nefes alan file",         2299.00, 20),
    ("LGF-SP-004", "Kamp Çadırı 3 Kişilik",         "Su geçirmez 3000 mm",             3899.00, 20),
    ("LGF-BK-001", "Veritabanı Sistemleri Kitabı",  "Türkçe çeviri, 3. baskı",          689.00, 10),
    ("LGF-BK-002", "Python ile Veri Bilimi",        "Uygulamalı rehber",                479.00, 10),
    ("LGF-BK-003", "Lojistik Yönetimi",             "Ders kitabı",                      559.00, 10),
    ("LGF-OF-001", "Ergonomik Ofis Sandalyesi",     "Bel destekli, file sırt",         6499.00, 20),
    ("LGF-OF-002", "Ayarlanabilir Laptop Standı",   "Alüminyum",                        699.00, 20),
    ("LGF-OF-003", "Masa Lambası LED",              "3 renk ısısı, USB",                599.00, 20),
    ("LGF-OF-004", "Eski Model Yazıcı P100",        "Üretimi durduruldu",              2199.00, 20),  # will be soft-deleted
    ("LGF-DEMO-01","Limited Edition Mekanik Klavye","Concurrency demo: only 1 unit",   4999.00, 20),
]
NP = len(products)
DEMO_PID = NP              # last product
DISCONTINUED_PID = NP - 1  # will become IsActive = FALSE

# ---------------------------------------------------------------- inventory (simulated state)
inv = {}  # (pid, wid) -> [onhand, reserved]
for pid in range(1, NP + 1):
    if pid == DEMO_PID:
        inv[(pid, 1)] = [1, 0]
        continue
    whs = random.sample([1, 2, 3, 4, 5], random.choice([3, 3, 4, 4, 5]))
    for wid in sorted(whs):
        big = pid in (7, 13, 16, 22)        # expensive items: lower stock
        scarce = pid in (1, 2, 5, 9, 15, 17)  # popular items spread thin -> split fulfilment
        if scarce:
            inv[(pid, wid)] = [random.randint(4, 9), 0]
        elif big:
            inv[(pid, wid)] = [random.randint(6, 30), 0]
        else:
            inv[(pid, wid)] = [random.randint(25, 110), 0]

# ---------------------------------------------------------------- customers
first = ["Ahmet","Mehmet","Ayşe","Fatma","Emre","Zeynep","Burak","Elif","Can","Selin",
         "Mert","Deniz","Ece","Kerem","Buse","Onur","Gizem","Kaan","İrem","Barış",
         "Cem","Ceren","Tolga","Melis","Uğur","Derya","Serkan","Pınar","Hakan","Nazlı"]
last  = ["Yılmaz","Kaya","Demir","Çelik","Şahin","Yıldız","Öztürk","Aydın","Arslan","Doğan",
         "Kılıç","Aslan","Çetin","Kara","Koç","Kurt","Özdemir","Polat","Erdoğan","Güneş",
         "Tekin","Aksoy","Bulut","Korkmaz","Ünal","Turan","Avcı","Sarı","Bozkurt","Taş"]
tr = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")

def tckn():
    while True:
        d = [random.randint(1, 9)] + [random.randint(0, 9) for _ in range(8)]
        d10 = ((d[0]+d[2]+d[4]+d[6]+d[8]) * 7 - (d[1]+d[3]+d[5]+d[7])) % 10
        d11 = (sum(d) + d10) % 10
        return "".join(map(str, d + [d10, d11]))

customers = []
used_tc = set()
for i in range(30):
    fn, ln = first[i], last[i]
    email = f"{fn.translate(tr).lower()}.{ln.translate(tr).lower()}{random.randint(1,99)}@" + \
            random.choice(["gmail.com", "hotmail.com", "outlook.com", "yandex.com"])
    phone = f"+905{random.randint(30,59)}{random.randint(1000000,9999999)}"
    t = tckn()
    while t in used_tc:
        t = tckn()
    used_tc.add(t)
    created = datetime(2026, 1, 5) + timedelta(days=random.randint(0, 140), hours=random.randint(8, 22))
    customers.append((i + 1, f"{fn} {ln}", email, phone if random.random() > 0.1 else None,
                      t if random.random() > 0.15 else None, created))
NC = len(customers)

# ---------------------------------------------------------------- write header + master data
emit("-- =====================================================================")
emit("--  LogiFlow — 02_data_seed.sql  (GENERATED by tools/generate_seed.py)")
emit("--  Run AFTER 01_schema_ddl.sql. Orders are driven through the real")
emit("--  lifecycle so triggers/procedures keep Inventory consistent.")
emit("--  NOTE: TCKN values are random but checksum-valid FAKE numbers.")
emit("-- =====================================================================")
emit("USE logiflow;")
emit("SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;")
emit()
emit("-- ---------- Warehouses ----------")
for w in warehouses:
    emit(f"INSERT INTO Warehouses (WarehouseID, WarehouseName, City, Address, IsActive) VALUES "
         f"({w[0]}, {q(w[1])}, {q(w[2])}, {q(w[3])}, {'TRUE' if w[4] else 'FALSE'});")
emit()
emit("-- ---------- Products ----------")
for i, p in enumerate(products, start=1):
    emit(f"INSERT INTO Products (ProductID, SKU, ProductName, Description, UnitPrice, VatRate, IsActive) VALUES "
         f"({i}, {q(p[0])}, {q(p[1])}, {q(p[2])}, {p[3]:.2f}, {p[4]:.2f}, TRUE);")
emit()
emit("-- ---------- Inventory (opening stock) ----------")
for (pid, wid), (oh, rs) in sorted(inv.items()):
    emit(f"INSERT INTO Inventory (ProductID, WarehouseID, QuantityOnHand, QuantityReserved) VALUES ({pid}, {wid}, {oh}, 0);")
emit()
emit("-- ---------- Customers ----------")
for c in customers:
    emit(f"INSERT INTO Customers (CustomerID, FullName, Email, Phone, NationalID, IsActive, CreatedAt) VALUES "
         f"({c[0]}, {q(c[1])}, {q(c[2])}, {q(c[3])}, {q(c[4])}, TRUE, {ts(c[5])});")
emit()

# ---------------------------------------------------------------- orders
N_ORDERS = 64
start = datetime(2026, 6, 1, 9, 0)
end = datetime(2026, 12, 10, 21, 0)
span = (end - start).total_seconds()
N_RECENT = 16
old_end = datetime(2026, 11, 24, 21, 0)
dates = sorted(start + timedelta(seconds=random.random() * (old_end - start).total_seconds())
               for _ in range(N_ORDERS - N_RECENT))
recent_start = datetime(2026, 11, 25, 9, 0)
dates += sorted(recent_start + timedelta(seconds=random.random() * (end - recent_start).total_seconds())
                for _ in range(N_RECENT))

# Final target status: old orders are finished, recent ones are in flight
targets = []
for d in dates[:N_ORDERS - N_RECENT]:
    r = random.random()
    targets.append("Cancelled" if r < 0.06 else ("CancelledAfterAlloc" if r < 0.10 else "Delivered"))
recent = (["Delivered"] * 2 + ["Shipped"] * 3 + ["Processing"] * 3 + ["Allocated"] * 3 +
          ["Confirmed"] * 2 + ["Pending"] * 2 + ["Cancelled"] * 1)
# older recent orders are further along the pipeline
recent.sort(key=lambda t: ["Delivered","Shipped","Processing","Cancelled","Allocated","Confirmed","Pending"].index(t))
targets += recent

ORDER_RANK = ["Pending", "Confirmed", "Allocated", "Processing", "Shipped", "Delivered"]
def reaches(target, step):
    if target == "Cancelled":
        return step == "Pending"
    if target == "CancelledAfterAlloc":
        return step in ("Pending", "Confirmed", "Allocated")
    return ORDER_RANK.index(step) <= ORDER_RANK.index(target)

def available(pid, wid):
    oh, rs = inv[(pid, wid)]
    return oh - rs

def wh_active(wid):
    return warehouses[wid - 1][4]

def simulate_allocate(items):
    """items: list of (order_item_id, pid, qty). Mirrors sp_allocate_order."""
    for _, pid, qty in sorted(items, key=lambda x: x[1]):
        tot = sum(available(pid, w) for (p, w) in inv if p == pid and wh_active(w))
        if tot < qty:
            return None
    allocs = []
    for oi_id, pid, qty in sorted(items, key=lambda x: x[1]):
        rem = qty
        while rem > 0:
            cands = [(available(pid, w), w) for (p, w) in inv if p == pid and wh_active(w) and available(pid, w) > 0]
            cands.sort(key=lambda x: (-x[0], x[1]))
            av, w = cands[0]
            take = min(av, rem)
            allocs.append((oi_id, pid, w, take))
            inv[(pid, w)][1] += take
            rem -= take
    return allocs

shipment_no = 0
order_item_id = 0
order_allocs = {}
invoice_orders = []  # (order_id, issued_at) in chronological order
post_updates = []    # timestamp fixes emitted at the end
carriers = ["Yurtici Kargo", "Aras Kargo", "MNG Kargo", "PTT Kargo", "Surat Kargo"]

orderable = [p for p in range(1, NP + 1) if p not in (DEMO_PID,)]
emit("-- ---------- Orders: each one walks the real lifecycle ----------")
for oid, (d, target) in enumerate(zip(dates, targets), start=1):
    cust = random.randint(1, NC)
    n_lines = random.choices([1, 2, 3, 4], weights=[35, 35, 20, 10])[0]
    pids = random.sample(orderable, n_lines)
    emit(f"-- Order {oid}  ({d:%Y-%m-%d})  target: {target}")
    emit(f"INSERT INTO Orders (OrderID, CustomerID, OrderDate) VALUES ({oid}, {cust}, {ts(d)});")
    items = []
    for pid in pids:
        order_item_id += 1
        if pid in (1, 2, 5, 9, 15, 17):          # scarce popular items: bulk buys force a split
            qty = random.choice([2, 4, 5, 6, 7])
        else:
            qty = random.choices([1, 2, 3, 4, 5], weights=[45, 25, 15, 10, 5])[0]
        price = products[pid - 1][3]
        vat = products[pid - 1][4]
        emit(f"INSERT INTO OrderItems (OrderItemID, OrderID, ProductID, Quantity, UnitPriceAtOrder, VatRateAtOrder) "
             f"VALUES ({order_item_id}, {oid}, {pid}, {qty}, {price:.2f}, {vat:.2f});")
        items.append((order_item_id, pid, qty))

    if target == "Cancelled":
        emit(f"UPDATE Orders SET Status = 'Cancelled' WHERE OrderID = {oid};")
        emit()
        continue
    if not reaches(target, "Confirmed"):
        emit()
        continue
    emit(f"UPDATE Orders SET Status = 'Confirmed' WHERE OrderID = {oid};")
    if not reaches(target, "Allocated"):
        emit()
        continue

    allocs = simulate_allocate(items)
    if allocs is None:   # not enough stock -> leave it Confirmed (realistic backlog)
        emit(f"-- (insufficient stock: order stays Confirmed)")
        emit()
        continue
    emit(f"CALL sp_allocate_order({oid});")
    order_allocs[oid] = allocs
    alloc_at = d + timedelta(minutes=random.randint(5, 90))
    post_updates.append(f"UPDATE OrderAllocations oa JOIN OrderItems oi ON oi.OrderItemID = oa.OrderItemID "
                        f"SET oa.AllocatedAt = {ts(alloc_at)} WHERE oi.OrderID = {oid};")

    if target == "CancelledAfterAlloc":
        emit(f"UPDATE Orders SET Status = 'Cancelled' WHERE OrderID = {oid};  -- trigger releases reservation")
        for _, pid, w, take in allocs:
            inv[(pid, w)][1] -= take
        emit()
        continue

    issued = d + timedelta(hours=random.randint(2, 20))
    if reaches(target, "Processing"):
        emit(f"UPDATE Orders SET Status = 'Processing' WHERE OrderID = {oid};")
        emit(f"CALL sp_issue_invoice({oid});")
        invoice_orders.append(oid)
        post_updates.append(f"UPDATE Invoices SET IssuedAt = {ts(issued)} WHERE OrderID = {oid};")
    if reaches(target, "Shipped"):
        shipment_no += 1
        created = d + timedelta(hours=random.randint(20, 30))
        shipped = created + timedelta(hours=random.randint(3, 20))
        tracking = f"TRK{2026}{shipment_no:05d}{random.randint(10,99)}"
        emit(f"INSERT INTO Shipments (ShipmentID, OrderID, TrackingNumber, Carrier, CreatedAt) VALUES "
             f"({shipment_no}, {oid}, {q(tracking)}, {q(random.choice(carriers))}, {ts(created)});")
        emit(f"UPDATE Shipments SET ShipmentStatus = 'Shipped', ShippedAt = {ts(shipped)} WHERE ShipmentID = {shipment_no};  -- order -> Shipped, stock deducted")
        for _, pid, w, take in allocs:
            inv[(pid, w)][0] -= take
            inv[(pid, w)][1] -= take
        if reaches(target, "Delivered"):
            delivered = shipped + timedelta(hours=random.randint(18, 96))
            emit(f"UPDATE Shipments SET ShipmentStatus = 'InTransit' WHERE ShipmentID = {shipment_no};")
            emit(f"UPDATE Shipments SET ShipmentStatus = 'Delivered', DeliveredAt = {ts(delivered)} WHERE ShipmentID = {shipment_no};")
        elif random.random() < 0.5:
            emit(f"UPDATE Shipments SET ShipmentStatus = 'InTransit' WHERE ShipmentID = {shipment_no};")
    emit()

# A cancelled shipment (label printed then voided) for an order still in Processing
proc_orders = [o for o, t in zip(range(1, N_ORDERS + 1), targets) if t == "Processing" and o in order_allocs]
if proc_orders:
    oid = proc_orders[0]
    shipment_no += 1
    emit(f"-- A voided shipment label (Preparing -> Cancelled) for order {oid}")
    emit(f"INSERT INTO Shipments (ShipmentID, OrderID, TrackingNumber, Carrier) VALUES "
         f"({shipment_no}, {oid}, 'TRK2026VOID{shipment_no:03d}', 'Aras Kargo');")
    emit(f"UPDATE Shipments SET ShipmentStatus = 'Cancelled' WHERE ShipmentID = {shipment_no};")
    emit()

# ---------------------------------------------------------------- transfers
emit("-- ---------- Warehouse transfers (stock moves via triggers, BR-14) ----------")
transfer_id = 0
t_start = datetime(2026, 9, 1, 8, 0)
plans = ["Completed"] * 10 + ["InTransit"] * 3 + ["Pending"] * 2 + ["Cancelled"] * 1
for k, final in enumerate(plans):
    # pick a product/source with enough available stock
    for _ in range(200):
        pid = random.choice([p for p in range(1, NP + 1) if p not in (DEMO_PID, DISCONTINUED_PID)])
        srcs = [w for (p, w) in inv if p == pid and wh_active(w) and available(pid, w) >= 15]
        if srcs:
            break
    src = random.choice(srcs)
    dst = random.choice([w for w in (1, 2, 3, 4, 5) if w != src])
    qty = random.randint(5, min(30, available(pid, src) - 5))
    transfer_id += 1
    created = t_start + timedelta(days=k * 6 + random.randint(0, 4), hours=random.randint(0, 9))
    emit(f"INSERT INTO WarehouseTransfers (TransferID, ProductID, SourceWarehouseID, DestinationWarehouseID, Quantity, CreatedAt) "
         f"VALUES ({transfer_id}, {pid}, {src}, {dst}, {qty}, {ts(created)});")
    if final == "Cancelled":
        emit(f"UPDATE WarehouseTransfers SET TransferStatus = 'Cancelled' WHERE TransferID = {transfer_id};")
    elif final in ("InTransit", "Completed"):
        emit(f"UPDATE WarehouseTransfers SET TransferStatus = 'InTransit' WHERE TransferID = {transfer_id};")
        inv[(pid, src)][0] -= qty
        if final == "Completed":
            done = created + timedelta(days=random.randint(1, 3), hours=random.randint(1, 8))
            emit(f"UPDATE WarehouseTransfers SET TransferStatus = 'Completed', CompletedAt = {ts(done)} WHERE TransferID = {transfer_id};")
            if (pid, dst) in inv:
                inv[(pid, dst)][0] += qty
            else:
                inv[(pid, dst)] = [qty, 0]
emit()

# ---------------------------------------------------------------- after-the-fact business events
emit("-- ---------- Historical timestamps (seed only: procedures stamp NOW()) ----------")
for u in post_updates:
    emit(u)
emit()
emit("-- ---------- Price increase AFTER many orders: proves UnitPriceAtOrder keeps history ----------")
for pid in (1, 6, 10, 17):
    emit(f"UPDATE Products SET UnitPrice = ROUND(UnitPrice * 1.15, 2) WHERE ProductID = {pid};")
emit()
emit("-- ---------- Soft delete examples ----------")
emit(f"UPDATE Products SET IsActive = FALSE WHERE ProductID = {DISCONTINUED_PID};  -- discontinued, kept for order history")
emit("UPDATE Customers SET IsActive = FALSE WHERE CustomerID = 29;")
emit("CALL sp_anonymize_customer(30);  -- KVKK erasure request example")
emit()
emit("-- ---------- Sanity check ----------")
emit("SELECT 'Customers' t, COUNT(*) n FROM Customers UNION ALL SELECT 'Products', COUNT(*) FROM Products")
emit("UNION ALL SELECT 'Warehouses', COUNT(*) FROM Warehouses UNION ALL SELECT 'Inventory', COUNT(*) FROM Inventory")
emit("UNION ALL SELECT 'Orders', COUNT(*) FROM Orders UNION ALL SELECT 'OrderItems', COUNT(*) FROM OrderItems")
emit("UNION ALL SELECT 'OrderAllocations', COUNT(*) FROM OrderAllocations UNION ALL SELECT 'Shipments', COUNT(*) FROM Shipments")
emit("UNION ALL SELECT 'WarehouseTransfers', COUNT(*) FROM WarehouseTransfers UNION ALL SELECT 'Invoices', COUNT(*) FROM Invoices")
emit("UNION ALL SELECT 'AuditLog', COUNT(*) FROM AuditLog;")

OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")

# expected final inventory (used by the test script)
exp = Path(__file__).resolve().parent / "expected_inventory.tsv"
exp.write_text("\n".join(f"{p}\t{w}\t{oh}\t{rs}" for (p, w), (oh, rs) in sorted(inv.items())) + "\n")
print(f"wrote {OUT} ({len(lines)} lines), orders={N_ORDERS}, items={order_item_id}, "
      f"shipments={shipment_no}, transfers={transfer_id}, invoices={len(invoice_orders)}")
