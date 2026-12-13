"""
LogiFlow — Streamlit client for the live MySQL database.
Run:  streamlit run app/app.py
Every screen reads/writes the real `logiflow` schema through db.py.
"""
import mysql.connector
import pandas as pd
import streamlit as st

import db

st.set_page_config(page_title="LogiFlow Fulfillment", page_icon="📦", layout="wide")

ORDER_FLOW = ["Pending", "Confirmed", "Allocated", "Processing", "Shipped", "Delivered", "Cancelled"]


# ---------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------
def flash(kind, text):
    st.session_state["flash"] = (kind, text)


def show_flash():
    if "flash" in st.session_state:
        kind, text = st.session_state.pop("flash")
        getattr(st, kind)(text)


def run_db(action, success_msg=None, rerun=True):
    """Execute a DB action; show a friendly message for any MySQL error."""
    try:
        result = action()
    except mysql.connector.Error as e:
        title, msg = db.friendly_error(e)
        st.error(f"**{title}**  \n{msg}")
        with st.expander("Raw MySQL error"):
            st.code(f"{e.errno} ({getattr(e, 'sqlstate', '')}): {e.msg}")
        return None
    if success_msg:
        flash("success", success_msg)
    if rerun:
        st.rerun()
    return result


def options(sql, label_col, id_col, params=None):
    df = db.query(sql, params)
    return {f"{r[label_col]} (#{r[id_col]})": int(r[id_col]) for _, r in df.iterrows()}


def money(x):
    return f"₺{float(x or 0):,.2f}"


def money_short(x):
    v = float(x or 0)
    return f"₺{v/1e6:.2f}M" if v >= 1e6 else (f"₺{v/1e3:.1f}K" if v >= 1e4 else f"₺{v:,.0f}")


# ---------------------------------------------------------------------
# connection check
# ---------------------------------------------------------------------
try:
    db.scalar("SELECT 1")
except mysql.connector.Error as e:
    t, m = db.friendly_error(e)
    st.error(f"**{t}**  \n{m}")
    st.stop()

st.sidebar.title("📦 LogiFlow")
st.sidebar.caption("Multi-Warehouse & Smart Order Fulfillment · live MySQL")
page = st.sidebar.radio("Screen", [
    "Dashboard", "Orders", "Customers", "Products", "Warehouses",
    "Inventory", "Warehouse Transfers", "Invoices & Compliance", "Integrity Tests",
])
st.sidebar.divider()
st.sidebar.caption(f"Connected to `{db.DB_CONFIG['database']}` @ {db.DB_CONFIG['host']}")
show_flash()


# =====================================================================
# DASHBOARD
# =====================================================================
if page == "Dashboard":
    st.title("Operations Dashboard")
    st.caption("All figures are computed live from MySQL views (vw_order_totals, vw_sales_monthly, vw_inventory_status).")

    k = db.query("""
        SELECT
          (SELECT COALESCE(SUM(GrandTotal),0) FROM vw_order_totals WHERE Status <> 'Cancelled') AS revenue,
          (SELECT COUNT(*) FROM Orders WHERE Status <> 'Cancelled')                           AS orders,
          (SELECT COUNT(*) FROM Orders WHERE Status IN ('Pending','Confirmed','Allocated','Processing')) AS open_orders,
          (SELECT COUNT(*) FROM vw_inventory_status WHERE StockLevel IN ('LOW','OUT'))         AS low_stock,
          (SELECT COUNT(*) FROM WarehouseTransfers WHERE TransferStatus IN ('Pending','InTransit')) AS open_transfers,
          (SELECT ROUND(AVG(GrandTotal),2) FROM vw_order_totals WHERE Status <> 'Cancelled')   AS aov
    """).iloc[0]
    c = st.columns(6)
    c[0].metric("Gross revenue", money_short(k.revenue), help=money(k.revenue))
    c[1].metric("Orders", int(k.orders))
    c[2].metric("Open orders", int(k.open_orders))
    c[3].metric("Avg order value", money_short(k.aov), help=money(k.aov))
    c[4].metric("Low / out-of-stock rows", int(k.low_stock))
    c[5].metric("Open transfers", int(k.open_transfers))

    left, right = st.columns(2)
    with left:
        st.subheader("Monthly gross revenue")
        m = db.query("SELECT SalesMonth, GrossRevenue, OrderCount FROM vw_sales_monthly ORDER BY SalesMonth")
        m["GrossRevenue"] = m["GrossRevenue"].astype(float)
        st.bar_chart(m, x="SalesMonth", y="GrossRevenue")
    with right:
        st.subheader("Orders by status")
        s = db.query("SELECT Status, COUNT(*) AS Orders FROM Orders GROUP BY Status")
        st.bar_chart(s, x="Status", y="Orders", horizontal=True)

    left, right = st.columns(2)
    with left:
        st.subheader("Available stock by warehouse")
        w = db.query("""SELECT WarehouseName, SUM(QuantityAvailable) AS Available, SUM(QuantityReserved) AS Reserved
                        FROM vw_inventory_status GROUP BY WarehouseName ORDER BY WarehouseName""")
        w[["Available", "Reserved"]] = w[["Available", "Reserved"]].astype(float)
        st.bar_chart(w, x="WarehouseName", y=["Available", "Reserved"], stack=True)
    with right:
        st.subheader("Top 5 products (units, non-cancelled)")
        t = db.query("""SELECT p.ProductName, SUM(oi.Quantity) AS Units
                        FROM OrderItems oi JOIN Orders o ON o.OrderID = oi.OrderID
                        JOIN Products p ON p.ProductID = oi.ProductID
                        WHERE o.Status <> 'Cancelled'
                        GROUP BY p.ProductName ORDER BY Units DESC LIMIT 5""")
        t["Units"] = t["Units"].astype(float)
        st.bar_chart(t, x="ProductName", y="Units", horizontal=True)

    st.subheader("⚠️ Stock alerts")
    st.dataframe(db.query("""SELECT SKU, ProductName, WarehouseName, QuantityOnHand, QuantityReserved,
                                    QuantityAvailable, StockLevel
                             FROM vw_inventory_status WHERE StockLevel IN ('LOW','OUT')
                             ORDER BY QuantityAvailable, ProductName"""),
                 width="stretch", hide_index=True)


# =====================================================================
# ORDERS
# =====================================================================
elif page == "Orders":
    st.title("Orders")
    tab_list, tab_new, tab_detail = st.tabs(["All orders", "➕ New order", "🔎 Order detail & actions"])

    with tab_list:
        status_filter = st.multiselect("Status", ORDER_FLOW, default=[])
        sql = "SELECT * FROM vw_order_totals"
        params = ()
        if status_filter:
            sql += " WHERE Status IN (" + ",".join(["%s"] * len(status_filter)) + ")"
            params = tuple(status_filter)
        sql += " ORDER BY OrderID DESC"
        st.dataframe(db.query(sql, params), width="stretch", hide_index=True)

    with tab_new:
        st.caption("Creates the order header and all lines in ONE transaction (all-or-nothing). "
                   "Prices and VAT are frozen from the catalogue by trigger trg_orderitems_bi.")
        custs = options("SELECT CustomerID, FullName FROM Customers WHERE IsActive = TRUE ORDER BY FullName",
                        "FullName", "CustomerID")
        prods = options("SELECT ProductID, CONCAT(SKU, ' – ', ProductName) AS Label FROM Products "
                        "WHERE IsActive = TRUE ORDER BY SKU", "Label", "ProductID")
        with st.form("new_order", clear_on_submit=False):
            cust = st.selectbox("Customer", list(custs))
            lines = st.data_editor(
                pd.DataFrame([{"Product": list(prods)[0], "Quantity": 1}]),
                column_config={
                    "Product": st.column_config.SelectboxColumn(options=list(prods), required=True),
                    "Quantity": st.column_config.NumberColumn(min_value=None, step=1, required=True),
                },
                num_rows="dynamic", width="stretch", key="order_lines")
            confirm_now = st.checkbox("Confirm immediately (Pending → Confirmed)", value=True)
            submitted = st.form_submit_button("Create order", type="primary")
        if submitted:
            def create():
                with db.transaction() as cur:
                    cur.execute("INSERT INTO Orders (CustomerID) VALUES (%s)", (custs[cust],))
                    oid = cur.lastrowid
                    for _, r in lines.dropna().iterrows():
                        cur.execute("INSERT INTO OrderItems (OrderID, ProductID, Quantity, UnitPriceAtOrder, VatRateAtOrder) "
                                    "VALUES (%s, %s, %s, NULL, NULL)",
                                    (oid, prods[r["Product"]], int(r["Quantity"])))
                    if confirm_now:
                        cur.execute("UPDATE Orders SET Status = 'Confirmed' WHERE OrderID = %s", (oid,))
                    return oid
            oid = run_db(create, rerun=False)
            if oid:
                flash("success", f"Order #{oid} created.")
                st.session_state["detail_order"] = oid
                st.rerun()

    with tab_detail:
        ids = db.query("SELECT OrderID FROM Orders ORDER BY OrderID DESC")["OrderID"].tolist()
        default = st.session_state.get("detail_order", ids[0] if ids else None)
        oid = st.selectbox("Order", ids, index=ids.index(default) if default in ids else 0)
        if oid:
            o = db.query("SELECT * FROM vw_order_totals WHERE OrderID = %s", (oid,)).iloc[0]
            c = st.columns(5)
            c[0].metric("Status", o.Status)
            c[1].metric("Customer", o.CustomerName)
            c[2].metric("Subtotal", money(o.Subtotal))
            c[3].metric("KDV", money(o.VatAmount))
            c[4].metric("Grand total", money(o.GrandTotal))

            st.markdown("**Lines** (BR-07: requested vs allocated)")
            st.dataframe(db.query("""SELECT f.OrderItemID, f.SKU, f.ProductName, f.Requested, f.Allocated,
                                            f.Unallocated, f.WarehousesUsed, oi.UnitPriceAtOrder, oi.VatRateAtOrder
                                     FROM vw_order_fulfillment f JOIN OrderItems oi ON oi.OrderItemID = f.OrderItemID
                                     WHERE f.OrderID = %s""", (oid,)), width="stretch", hide_index=True)
            alloc = db.query("""SELECT p.ProductName, w.WarehouseName, oa.AllocatedQuantity, oa.AllocatedAt
                                FROM OrderAllocations oa JOIN OrderItems oi ON oi.OrderItemID = oa.OrderItemID
                                JOIN Products p ON p.ProductID = oi.ProductID
                                JOIN Warehouses w ON w.WarehouseID = oa.WarehouseID
                                WHERE oi.OrderID = %s""", (oid,))
            if not alloc.empty:
                st.markdown("**Warehouse allocations** (split fulfilment)")
                st.dataframe(alloc, width="stretch", hide_index=True)
            ship = db.query("SELECT ShipmentID, TrackingNumber, Carrier, ShipmentStatus, ShippedAt, DeliveredAt "
                            "FROM Shipments WHERE OrderID = %s", (oid,))
            if not ship.empty:
                st.markdown("**Shipments**")
                st.dataframe(ship, width="stretch", hide_index=True)
            inv = db.query("SELECT InvoiceNo, IssuedAt, Status FROM Invoices WHERE OrderID = %s", (oid,))
            if not inv.empty:
                st.markdown(f"**Invoice:** `{inv.iat[0, 0]}` ({inv.iat[0, 2]})")

            st.divider()
            st.markdown("**Lifecycle actions**")
            a = st.columns(4)
            if o.Status == "Pending":
                if a[0].button("✅ Confirm"):
                    run_db(lambda: db.execute("UPDATE Orders SET Status='Confirmed' WHERE OrderID=%s", (oid,)),
                           f"Order #{oid} confirmed.")
            if o.Status == "Confirmed":
                if a[0].button("🏭 Allocate stock (sp_allocate_order)", type="primary"):
                    run_db(lambda: db.call_procedure("sp_allocate_order", (oid,)),
                           f"Order #{oid} allocated across warehouses (SELECT … FOR UPDATE).")
            if o.Status == "Allocated":
                if a[0].button("⚙️ Start processing"):
                    run_db(lambda: db.execute("UPDATE Orders SET Status='Processing' WHERE OrderID=%s", (oid,)),
                           f"Order #{oid} is now Processing.")
            if o.Status in ("Allocated", "Processing", "Shipped", "Delivered") and inv.empty:
                if a[1].button("🧾 Issue invoice (gapless)"):
                    run_db(lambda: db.call_procedure("sp_issue_invoice", (oid,)), "Invoice issued.")
            if o.Status == "Processing":
                active = ship[ship.ShipmentStatus == "Preparing"] if not ship.empty else ship
                if active.empty:
                    with a[2].popover("📦 Create shipment"):
                        trk = st.text_input("Tracking number", value=f"TRK{oid:05d}")
                        car = st.selectbox("Carrier", ["Yurtici Kargo", "Aras Kargo", "MNG Kargo", "PTT Kargo", "Surat Kargo"])
                        if st.button("Create"):
                            run_db(lambda: db.execute("INSERT INTO Shipments (OrderID, TrackingNumber, Carrier) "
                                                      "VALUES (%s,%s,%s)", (oid, trk, car)), "Shipment created.")
                else:
                    sid = int(active.iat[0, 0])
                    if a[2].button("🚚 Mark shipped"):
                        run_db(lambda: db.execute("UPDATE Shipments SET ShipmentStatus='Shipped' WHERE ShipmentID=%s", (sid,)),
                               "Shipped — trigger moved order to Shipped and deducted stock.")
            if o.Status == "Shipped" and not ship.empty:
                active_ship = ship[ship.ShipmentStatus.isin(["Shipped", "InTransit"])]
                if not active_ship.empty:
                    sid = int(active_ship.iat[0, 0])
                    if a[0].button("📬 Mark delivered"):
                        run_db(lambda: db.execute("UPDATE Shipments SET ShipmentStatus='Delivered' WHERE ShipmentID=%s", (sid,)),
                               "Delivered.")
            if o.Status in ("Pending", "Confirmed", "Allocated", "Processing"):
                if a[3].button("✖ Cancel order"):
                    run_db(lambda: db.execute("UPDATE Orders SET Status='Cancelled' WHERE OrderID=%s", (oid,)),
                           "Order cancelled — reserved stock released by trigger.")

            with st.expander("Force a status (demonstrates the BR-12 state-machine trigger)"):
                new = st.selectbox("Set status to", ORDER_FLOW, key="force_status")
                if st.button("Apply UPDATE"):
                    run_db(lambda: db.execute("UPDATE Orders SET Status=%s WHERE OrderID=%s", (new, oid)),
                           f"Status changed to {new}.")

            if o.Status == "Pending":
                with st.expander("Edit lines (allowed only while Pending)"):
                    items = db.query("SELECT oi.OrderItemID, p.ProductName, oi.Quantity FROM OrderItems oi "
                                     "JOIN Products p ON p.ProductID = oi.ProductID WHERE OrderID=%s", (oid,))
                    for _, r in items.iterrows():
                        c1, c2, c3 = st.columns([3, 1, 1])
                        c1.write(r.ProductName)
                        q = c2.number_input("Qty", value=int(r.Quantity), step=1, key=f"q{r.OrderItemID}",
                                            label_visibility="collapsed")
                        if c3.button("Save", key=f"s{r.OrderItemID}"):
                            run_db(lambda r=r, q=q: db.execute("UPDATE OrderItems SET Quantity=%s WHERE OrderItemID=%s",
                                                               (int(q), int(r.OrderItemID))), "Line updated.")
                        if c3.button("Remove", key=f"d{r.OrderItemID}"):
                            run_db(lambda r=r: db.execute("DELETE FROM OrderItems WHERE OrderItemID=%s",
                                                          (int(r.OrderItemID),)), "Line removed.")


# =====================================================================
# CUSTOMERS
# =====================================================================
elif page == "Customers":
    st.title("Customers")
    show_raw = st.toggle("Admin view: show unmasked personal data", value=False,
                         help="By default the UI reads vw_customers_masked (KVKK data minimisation).")
    if show_raw:
        st.warning("Unmasked PII is visible. Access to personal data should be limited to authorised staff.")
        st.dataframe(db.query("SELECT * FROM Customers ORDER BY CustomerID"), width="stretch", hide_index=True)
    else:
        st.dataframe(db.query("SELECT * FROM vw_customers_masked ORDER BY CustomerID"),
                     width="stretch", hide_index=True)

    t_new, t_edit = st.tabs(["➕ Register customer", "✏️ Edit / deactivate / delete"])
    with t_new:
        with st.form("new_cust", clear_on_submit=True):
            c1, c2 = st.columns(2)
            name = c1.text_input("Full name")
            email = c2.text_input("E-mail")
            phone = c1.text_input("Phone", placeholder="+905321234567")
            tc = c2.text_input("TCKN (optional)", max_chars=11)
            if st.form_submit_button("Register", type="primary"):
                run_db(lambda: db.execute("INSERT INTO Customers (FullName, Email, Phone, NationalID) VALUES (%s,%s,%s,%s)",
                                          (name.strip(), email.strip(), phone.strip() or None, tc.strip() or None)),
                       f"Customer {name} registered.")
    with t_edit:
        custs = options("SELECT CustomerID, FullName FROM Customers ORDER BY CustomerID", "FullName", "CustomerID")
        sel = st.selectbox("Customer", list(custs))
        cid = custs[sel]
        r = db.query("SELECT * FROM Customers WHERE CustomerID=%s", (cid,)).iloc[0]
        with st.form("edit_cust"):
            c1, c2 = st.columns(2)
            name = c1.text_input("Full name", r.FullName)
            email = c2.text_input("E-mail", r.Email)
            phone = c1.text_input("Phone", r.Phone or "")
            tc = c2.text_input("TCKN", r.NationalID or "", max_chars=11)
            active = st.checkbox("Active", bool(r.IsActive))
            if st.form_submit_button("Save changes", type="primary"):
                run_db(lambda: db.execute("UPDATE Customers SET FullName=%s, Email=%s, Phone=%s, NationalID=%s, IsActive=%s "
                                          "WHERE CustomerID=%s",
                                          (name, email, phone or None, tc or None, active, cid)), "Customer updated.")
        c1, c2 = st.columns(2)
        if c1.button("🕶 Anonymize (KVKK erasure request)"):
            run_db(lambda: db.call_procedure("sp_anonymize_customer", (cid,)),
                   "Personal data anonymized; orders and invoices keep their integrity.")
        if c2.button("🗑 Hard delete", type="secondary"):
            run_db(lambda: db.execute("DELETE FROM Customers WHERE CustomerID=%s", (cid,)), "Customer deleted.")


# =====================================================================
# PRODUCTS
# =====================================================================
elif page == "Products":
    st.title("Product catalogue")
    st.dataframe(db.query("""SELECT p.*, COALESCE(SUM(i.QuantityOnHand - i.QuantityReserved),0) AS TotalAvailable
                             FROM Products p LEFT JOIN Inventory i ON i.ProductID = p.ProductID
                             GROUP BY p.ProductID ORDER BY p.ProductID"""), width="stretch", hide_index=True)
    t_new, t_edit = st.tabs(["➕ Add product", "✏️ Edit / deactivate / delete"])
    with t_new:
        with st.form("new_prod", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            sku = c1.text_input("SKU")
            name = c2.text_input("Name")
            price = c3.number_input("Unit price (₺)", value=0.0, step=10.0)
            desc = st.text_input("Description")
            vat = st.selectbox("KDV %", [20.0, 10.0, 1.0, 0.0])
            if st.form_submit_button("Add", type="primary"):
                run_db(lambda: db.execute("INSERT INTO Products (SKU, ProductName, Description, UnitPrice, VatRate) "
                                          "VALUES (%s,%s,%s,%s,%s)", (sku, name, desc or None, price, vat)),
                       f"Product {sku} added.")
    with t_edit:
        prods = options("SELECT ProductID, CONCAT(SKU,' – ',ProductName) AS L FROM Products ORDER BY ProductID", "L", "ProductID")
        pid = prods[st.selectbox("Product", list(prods))]
        r = db.query("SELECT * FROM Products WHERE ProductID=%s", (pid,)).iloc[0]
        with st.form("edit_prod"):
            c1, c2 = st.columns(2)
            name = c1.text_input("Name", r.ProductName)
            price = c2.number_input("Unit price (₺)", value=float(r.UnitPrice), step=10.0)
            desc = st.text_input("Description", r.Description or "")
            active = st.checkbox("Active (sellable)", bool(r.IsActive))
            st.caption("Changing the price does NOT change old orders — they keep UnitPriceAtOrder.")
            if st.form_submit_button("Save", type="primary"):
                run_db(lambda: db.execute("UPDATE Products SET ProductName=%s, UnitPrice=%s, Description=%s, IsActive=%s "
                                          "WHERE ProductID=%s", (name, price, desc or None, active, pid)), "Product updated.")
        if st.button("🗑 Hard delete product"):
            run_db(lambda: db.execute("DELETE FROM Products WHERE ProductID=%s", (pid,)), "Product deleted.")


# =====================================================================
# WAREHOUSES
# =====================================================================
elif page == "Warehouses":
    st.title("Warehouses")
    st.dataframe(db.query("""SELECT w.*, COUNT(i.InventoryID) AS ProductLines,
                                    COALESCE(SUM(i.QuantityOnHand),0) AS UnitsOnHand
                             FROM Warehouses w LEFT JOIN Inventory i ON i.WarehouseID = w.WarehouseID
                             GROUP BY w.WarehouseID ORDER BY w.WarehouseID"""), width="stretch", hide_index=True)
    t_new, t_edit = st.tabs(["➕ Add warehouse", "✏️ Edit / deactivate / delete"])
    with t_new:
        with st.form("new_wh", clear_on_submit=True):
            c1, c2 = st.columns(2)
            name = c1.text_input("Name")
            city = c2.text_input("City")
            addr = st.text_input("Address")
            if st.form_submit_button("Add", type="primary"):
                run_db(lambda: db.execute("INSERT INTO Warehouses (WarehouseName, City, Address) VALUES (%s,%s,%s)",
                                          (name, city, addr)), f"Warehouse {name} added.")
    with t_edit:
        whs = options("SELECT WarehouseID, WarehouseName FROM Warehouses ORDER BY WarehouseID", "WarehouseName", "WarehouseID")
        wid = whs[st.selectbox("Warehouse", list(whs))]
        r = db.query("SELECT * FROM Warehouses WHERE WarehouseID=%s", (wid,)).iloc[0]
        with st.form("edit_wh"):
            c1, c2 = st.columns(2)
            name = c1.text_input("Name", r.WarehouseName)
            city = c2.text_input("City", r.City)
            addr = st.text_input("Address", r.Address)
            active = st.checkbox("Active (used for allocation)", bool(r.IsActive))
            if st.form_submit_button("Save", type="primary"):
                run_db(lambda: db.execute("UPDATE Warehouses SET WarehouseName=%s, City=%s, Address=%s, IsActive=%s "
                                          "WHERE WarehouseID=%s", (name, city, addr, active, wid)), "Warehouse updated.")
        if st.button("🗑 Hard delete warehouse"):
            run_db(lambda: db.execute("DELETE FROM Warehouses WHERE WarehouseID=%s", (wid,)), "Warehouse deleted.")


# =====================================================================
# INVENTORY
# =====================================================================
elif page == "Inventory":
    st.title("Inventory")
    st.caption("QuantityAvailable is not a stored column — it is computed by vw_inventory_status (Steve Conger).")
    whs = ["All"] + db.query("SELECT WarehouseName FROM Warehouses ORDER BY WarehouseName")["WarehouseName"].tolist()
    c1, c2 = st.columns(2)
    wf = c1.selectbox("Warehouse", whs)
    lf = c2.multiselect("Stock level", ["OK", "LOW", "OUT"])
    sql, prm = "SELECT * FROM vw_inventory_status WHERE 1=1", []
    if wf != "All":
        sql += " AND WarehouseName=%s"; prm.append(wf)
    if lf:
        sql += " AND StockLevel IN (" + ",".join(["%s"] * len(lf)) + ")"; prm += lf
    st.dataframe(db.query(sql + " ORDER BY ProductID, WarehouseID", tuple(prm)), width="stretch", hide_index=True)

    t_add, t_adj = st.tabs(["➕ Stock a product in a warehouse", "± Adjust / remove stock row"])
    with t_add:
        prods = options("SELECT ProductID, CONCAT(SKU,' – ',ProductName) AS L FROM Products WHERE IsActive ORDER BY SKU", "L", "ProductID")
        whd = options("SELECT WarehouseID, WarehouseName FROM Warehouses WHERE IsActive ORDER BY WarehouseName", "WarehouseName", "WarehouseID")
        with st.form("inv_add"):
            p = st.selectbox("Product", list(prods))
            w = st.selectbox("Warehouse", list(whd))
            q = st.number_input("Opening quantity", value=10, step=1)
            if st.form_submit_button("Add inventory row", type="primary"):
                run_db(lambda: db.execute("INSERT INTO Inventory (ProductID, WarehouseID, QuantityOnHand) VALUES (%s,%s,%s)",
                                          (prods[p], whd[w], int(q))), "Inventory row created.")
    with t_adj:
        rows = options("""SELECT InventoryID, CONCAT(SKU,' @ ',WarehouseName,'  (on hand ',QuantityOnHand,
                                 ', reserved ',QuantityReserved,')') AS L FROM vw_inventory_status ORDER BY SKU""",
                       "L", "InventoryID")
        iid = rows[st.selectbox("Inventory row", list(rows))]
        delta = st.number_input("Change on-hand quantity by (goods received + / damaged −)", value=0, step=1)
        c1, c2 = st.columns(2)
        if c1.button("Apply adjustment", type="primary"):
            run_db(lambda: db.execute("UPDATE Inventory SET QuantityOnHand = QuantityOnHand + %s WHERE InventoryID=%s",
                                      (int(delta), iid)), "Stock adjusted.")
        if c2.button("🗑 Remove row (only if empty)"):
            def remove():
                n, _ = db.execute("DELETE FROM Inventory WHERE InventoryID=%s AND QuantityOnHand=0 AND QuantityReserved=0", (iid,))
                if n == 0:
                    raise mysql.connector.Error(errno=1644, msg="Row still holds stock (on hand or reserved) — BR-05.")
            run_db(remove, "Empty inventory row removed.")


# =====================================================================
# WAREHOUSE TRANSFERS
# =====================================================================
elif page == "Warehouse Transfers":
    st.title("Warehouse transfers")
    st.dataframe(db.query("""SELECT t.TransferID, p.SKU, p.ProductName, s.WarehouseName AS Source,
                                    d.WarehouseName AS Destination, t.Quantity, t.TransferStatus, t.CreatedAt, t.CompletedAt
                             FROM WarehouseTransfers t JOIN Products p ON p.ProductID = t.ProductID
                             JOIN Warehouses s ON s.WarehouseID = t.SourceWarehouseID
                             JOIN Warehouses d ON d.WarehouseID = t.DestinationWarehouseID
                             ORDER BY t.TransferID DESC"""), width="stretch", hide_index=True)
    t_new, t_act = st.tabs(["➕ New transfer", "▶ Dispatch / complete / cancel"])
    with t_new:
        prods = options("SELECT ProductID, CONCAT(SKU,' – ',ProductName) AS L FROM Products WHERE IsActive ORDER BY SKU", "L", "ProductID")
        whd = options("SELECT WarehouseID, WarehouseName FROM Warehouses WHERE IsActive ORDER BY WarehouseName", "WarehouseName", "WarehouseID")
        with st.form("new_tr"):
            p = st.selectbox("Product", list(prods))
            c1, c2, c3 = st.columns(3)
            s = c1.selectbox("Source", list(whd))
            d = c2.selectbox("Destination", list(whd), index=1 if len(whd) > 1 else 0)
            q = c3.number_input("Quantity", value=5, step=1)
            if st.form_submit_button("Create transfer request", type="primary"):
                run_db(lambda: db.execute("INSERT INTO WarehouseTransfers (ProductID, SourceWarehouseID, DestinationWarehouseID, Quantity) "
                                          "VALUES (%s,%s,%s,%s)", (prods[p], whd[s], whd[d], int(q))), "Transfer created (Pending).")
    with t_act:
        trs = db.query("SELECT TransferID, TransferStatus FROM WarehouseTransfers ORDER BY TransferID DESC")
        lab = {f"#{r.TransferID} – {r.TransferStatus}": int(r.TransferID) for _, r in trs.iterrows()}
        tid = lab[st.selectbox("Transfer", list(lab))]
        c1, c2, c3 = st.columns(3)
        if c1.button("🚚 Dispatch (Pending → InTransit)"):
            run_db(lambda: db.execute("UPDATE WarehouseTransfers SET TransferStatus='InTransit' WHERE TransferID=%s", (tid,)),
                   "Dispatched — source stock deducted in the same transaction.")
        if c2.button("✅ Complete (InTransit → Completed)", type="primary"):
            run_db(lambda: db.execute("UPDATE WarehouseTransfers SET TransferStatus='Completed' WHERE TransferID=%s", (tid,)),
                   "Completed — destination stock increased.")
        if c3.button("✖ Cancel"):
            run_db(lambda: db.execute("UPDATE WarehouseTransfers SET TransferStatus='Cancelled' WHERE TransferID=%s", (tid,)),
                   "Transfer cancelled.")
        st.caption("Clicking Complete twice is rejected by trigger trg_transfers_bu (BR-11) — no double stock addition.")


# =====================================================================
# INVOICES & COMPLIANCE
# =====================================================================
elif page == "Invoices & Compliance":
    st.title("Invoices & compliance")
    t1, t2, t3 = st.tabs(["🧾 Invoice register", "🔢 Gapless numbering audit", "🛡 KVKK audit log"])
    with t1:
        reg = db.query("SELECT * FROM vw_invoice_register ORDER BY FiscalYear, SequenceNo")
        st.dataframe(reg, width="stretch", hide_index=True)
        issued = reg[reg.InvoiceStatus == "Issued"]
        if not issued.empty:
            inv_lab = {r.InvoiceNo: int(r.InvoiceID) for _, r in issued.iterrows()}
            sel = st.selectbox("Cancel an invoice (number is kept — never deleted)", list(inv_lab))
            if st.button("Cancel invoice"):
                run_db(lambda: db.execute("UPDATE Invoices SET Status='Cancelled' WHERE InvoiceID=%s", (inv_lab[sel],)),
                       f"Invoice {sel} cancelled; its number stays in the sequence.")
    with t2:
        st.markdown("Numbers come from `DocumentSequences` under `SELECT … FOR UPDATE` inside `sp_issue_invoice`; "
                    "a failed issue rolls back the counter too, so no number is ever skipped.")
        gaps = db.query("""WITH seq AS (SELECT FiscalYear, SequenceNo,
                                  LAG(SequenceNo) OVER (PARTITION BY FiscalYear ORDER BY SequenceNo) AS PrevNo
                                  FROM Invoices)
                           SELECT FiscalYear, PrevNo AS GapAfter, SequenceNo AS NextFound
                           FROM seq WHERE PrevNo IS NOT NULL AND SequenceNo <> PrevNo + 1""")
        summ = db.query("""SELECT FiscalYear, MIN(SequenceNo) AS FirstNo, MAX(SequenceNo) AS LastNo, COUNT(*) AS Issued
                           FROM Invoices GROUP BY FiscalYear""")
        st.dataframe(summ, width="stretch", hide_index=True)
        if gaps.empty:
            st.success("✅ No gaps: every invoice number in the range exists exactly once.")
        else:
            st.error("Gaps detected!")
            st.dataframe(gaps)
    with t3:
        st.dataframe(db.query("SELECT * FROM AuditLog ORDER BY AuditID DESC LIMIT 200"),
                     width="stretch", hide_index=True)


# =====================================================================
# INTEGRITY TESTS  (one click per MySQL error class — for the live demo)
# =====================================================================
elif page == "Integrity Tests":
    st.title("Integrity tests")
    st.caption("Each button sends a deliberately invalid statement to MySQL. The database rejects it and the "
               "application translates the error code. Nothing is changed.")
    tests = [
        ("1062 · Duplicate e-mail (UNIQUE)",
         "INSERT INTO Customers (FullName, Email) SELECT 'Test User', Email FROM Customers LIMIT 1"),
        ("1062 · Duplicate SKU (UNIQUE)",
         "INSERT INTO Products (SKU, ProductName, UnitPrice) VALUES ('LGF-EL-001', 'Copy', 10)"),
        ("1451 · Delete a customer who has orders (ON DELETE RESTRICT)",
         "DELETE FROM Customers WHERE CustomerID = (SELECT CustomerID FROM Orders LIMIT 1)"),
        ("1451 · Delete a warehouse that holds stock",
         "DELETE FROM Warehouses WHERE WarehouseID = 1"),
        ("1452 · Order for a customer that does not exist (FK)",
         "INSERT INTO Orders (CustomerID) VALUES (999999)"),
        ("3819 · Negative stock (CHECK, BR-05)",
         "UPDATE Inventory SET QuantityOnHand = -5 WHERE InventoryID = 1"),
        ("3819 · Transfer to the same warehouse (CHECK, BR-09)",
         "INSERT INTO WarehouseTransfers (ProductID, SourceWarehouseID, DestinationWarehouseID, Quantity) VALUES (1, 1, 1, 5)"),
        ("3819 · Zero quantity order line (CHECK, BR-03)",
         "UPDATE OrderItems oi JOIN Orders o ON o.OrderID = oi.OrderID SET oi.Quantity = 0 WHERE o.Status = 'Pending'"),
        ("1644 · Illegal status jump Delivered → Pending (trigger, BR-12)",
         "UPDATE Orders SET Status = 'Pending' WHERE Status = 'Delivered' LIMIT 1"),
        ("1644 · Complete an already completed transfer (trigger, BR-11)",
         "UPDATE WarehouseTransfers SET TransferStatus = 'Completed' WHERE TransferStatus = 'Completed' LIMIT 1"),
        ("1644 · Delete an invoice (legal numbering)",
         "DELETE FROM Invoices LIMIT 1"),
    ]
    for label, sql in tests:
        c1, c2 = st.columns([2, 3])
        with c1:
            clicked = st.button(label, width="stretch")
        with c2:
            st.code(sql, language="sql", wrap_lines=True)
        if clicked:
            r = run_db(lambda sql=sql: db.execute(sql), rerun=False)
            if r is not None:
                st.warning(f"Unexpected: statement succeeded ({r[0]} rows).")
