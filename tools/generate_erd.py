"""
Generates the physical Crow's Foot ERD directly from the LIVE MySQL
catalogue (information_schema), so the diagram can never drift from the
database. Output: docs/ERD_logiflow.svg and docs/ERD_logiflow.png

Requires: graphviz (`dot` on PATH), mysql-connector-python.
Usage:    DB_PASSWORD=... python3 tools/generate_erd.py

Notation (crow's foot, Graphviz arrow shapes):
  parent end  ||  exactly one          (FK column is NOT NULL)
  child end   o<  zero or many         (FK column not unique)
  child end   o|  zero or one          (FK column has its own UNIQUE key -> 1:1)
"""
import os
import subprocess
from collections import defaultdict
from html import escape
from pathlib import Path

import mysql.connector

DB = os.getenv("DB_NAME", "logiflow")
conn = mysql.connector.connect(host=os.getenv("DB_HOST", "127.0.0.1"), user=os.getenv("DB_USER", "root"),
                               password=os.getenv("DB_PASSWORD", ""), database=DB)
cur = conn.cursor()

cur.execute("""SELECT TABLE_NAME FROM information_schema.TABLES
               WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE'""", (DB,))
tables = [r[0] for r in cur.fetchall()]

cur.execute("""SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_KEY, ORDINAL_POSITION
               FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME, ORDINAL_POSITION""", (DB,))
columns = defaultdict(list)
for t, c, typ, nul, key, _ in cur.fetchall():
    columns[t].append((c, typ, nul, key))

cur.execute("""SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME, CONSTRAINT_NAME
               FROM information_schema.KEY_COLUMN_USAGE
               WHERE TABLE_SCHEMA=%s AND REFERENCED_TABLE_NAME IS NOT NULL""", (DB,))
fks = cur.fetchall()
fk_cols = {(t, c) for t, c, *_ in fks}

# unique (non-PK) indexes: single-column ones make a 1:1 relationship
cur.execute("""SELECT TABLE_NAME, INDEX_NAME, GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX)
               FROM information_schema.STATISTICS
               WHERE TABLE_SCHEMA=%s AND NON_UNIQUE=0 AND INDEX_NAME<>'PRIMARY'
               GROUP BY TABLE_NAME, INDEX_NAME""", (DB,))
uq_cols, single_uq = defaultdict(dict), set()
comp_no = defaultdict(int)
for t, idx, cols in sorted(cur.fetchall()):
    cl = cols.split(",")
    if len(cl) == 1:
        single_uq.add((t, cl[0]))
        uq_cols[t].setdefault(cl[0], []).append("UK")
    else:                       # composite UNIQUE key -> U1, U2 ... (same label on every member column)
        comp_no[t] += 1
        for c in cl:
            uq_cols[t].setdefault(c, []).append(f"U{comp_no[t]}")

GROUPS = {
    "Customers": "#fde2e2", "Orders": "#fde2e2", "OrderItems": "#fde2e2", "OrderAllocations": "#ffe9c7",
    "Products": "#dbe8fb", "Warehouses": "#dbe8fb", "Inventory": "#dbe8fb", "WarehouseTransfers": "#dbe8fb",
    "Shipments": "#e3f3e1", "Invoices": "#ffe9c7", "DocumentSequences": "#ffe9c7", "AuditLog": "#ececec",
}
NEW_IN_LAB3 = {"OrderAllocations", "Invoices", "DocumentSequences", "AuditLog"}


def short_type(typ):
    typ = typ.replace("tinyint(1)", "boolean")
    if typ.startswith("enum("):
        vals = typ[5:-1].replace("'", "").split(",")
        return "ENUM", ", ".join(vals)
    return typ.upper(), None


lines = ['digraph ERD {',
         '  graph [rankdir=LR, splines=true, nodesep=0.45, ranksep=1.6, fontname="Helvetica", pad=0.3, bgcolor="white"];',
         '  node  [shape=plaintext, fontname="Helvetica"];',
         '  edge  [color="#2f4f6f", penwidth=1.3, dir=both, arrowsize=1.1];']
for t in tables:
    bg = GROUPS.get(t, "#eeeeee")
    title = t + ("  ★ NEW" if t in NEW_IN_LAB3 else "")
    rows = [f'<TR><TD COLSPAN="3" BGCOLOR="{bg}" ALIGN="CENTER"><B>{escape(title)}</B></TD></TR>']
    for c, typ, nul, key in columns[t]:
        tags = []
        if key == "PRI":
            tags.append("PK")
        if (t, c) in fk_cols:
            tags.append("FK")
        tags += uq_cols[t].get(c, [])
        tag = ",".join(tags) or " "
        st, enum_vals = short_type(typ)
        name = f"<U>{escape(c)}</U>" if key == "PRI" else escape(c)
        if (t, c) in fk_cols:
            name = f"<B>{name}</B>"
        type_cell = escape(st)
        if nul == "NO":
            type_cell += '<FONT POINT-SIZE="8" COLOR="#666666"> NN</FONT>'
        if enum_vals:
            type_cell += f'<BR/><FONT POINT-SIZE="7" COLOR="#555555">{escape(enum_vals)}</FONT>'
        rows.append(f'<TR><TD PORT="{c}_l" ALIGN="LEFT" WIDTH="34"><FONT POINT-SIZE="9" COLOR="#8a1c1c">{tag}</FONT></TD>'
                    f'<TD ALIGN="LEFT">{name}</TD><TD PORT="{c}_r" ALIGN="LEFT">{type_cell}</TD></TR>')
    lines.append(f'  {t} [label=<<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" CELLPADDING="4" COLOR="#7a8ca3">'
                 + "".join(rows) + '</TABLE>>];')

for t, c, rt, rc, cname in fks:
    child_end = "teeodot" if (t, c) in single_uq else "crowodot"
    lines.append(f'  {t}:{c}_r:e -> {rt}:{rc}_l:w [arrowtail={child_end}, arrowhead=teetee];')
lines.append("}")

out = Path(__file__).resolve().parent.parent / "docs"
out.mkdir(exist_ok=True)
dot_src = out / "ERD_logiflow.dot"
dot_src.write_text("\n".join(lines), encoding="utf-8")
subprocess.run(["dot", "-Tsvg", str(dot_src), "-o", str(out / "ERD_logiflow.svg")], check=True)
subprocess.run(["dot", "-Tpng", "-Gdpi=170", str(dot_src), "-o", str(out / "ERD_logiflow.png")], check=True)
print(f"ERD written: {len(tables)} tables, {len(fks)} relationships -> {out}")
