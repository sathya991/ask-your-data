"""Build erp.db: the Chinook sample data reshaped to look like an ERP system.

Real business databases are hard for text-to-SQL because of cryptic names,
codes instead of names, integer dates and business rules. This script turns the
clean Chinook data into that shape (deterministically) so the evaluation tests
the hard part:

  - cryptic table/column names (SO_HDR, NET_AMT, DOC_DT, ...)
  - dates stored as integers YYYYMMDD
  - country and role codes that need lookup tables
  - credit notes (DOC_TYP = 'CRN') stored as POSITIVE amounts that must be subtracted
  - a fiscal year that starts on 1 April

Run: python build_db.py   (reads chinook.db, writes erp.db)
"""
import os
import sqlite3

SRC, DST = "chinook.db", "erp.db"

COUNTRY_CODES = {
    "Argentina": "AR", "Australia": "AU", "Austria": "AT", "Belgium": "BE", "Brazil": "BR",
    "Canada": "CA", "Chile": "CL", "Czech Republic": "CZ", "Denmark": "DK", "Finland": "FI",
    "France": "FR", "Germany": "DE", "Hungary": "HU", "India": "IN", "Ireland": "IE",
    "Italy": "IT", "Netherlands": "NL", "Norway": "NO", "Poland": "PL", "Portugal": "PT",
    "Spain": "ES", "Sweden": "SE", "USA": "US", "United Kingdom": "GB",
}
ROLE_CODES = {
    "General Manager": "GM", "Sales Manager": "SM", "Sales Support Agent": "SSA",
    "IT Manager": "ITM", "IT Staff": "ITS",
}


def build():
    if os.path.exists(DST):
        os.remove(DST)
    src = sqlite3.connect(SRC)
    dst = sqlite3.connect(DST)
    dst.executescript("""
    CREATE TABLE CNTRY_MST (CNTRY_CD TEXT PRIMARY KEY, CNTRY_NM TEXT);
    CREATE TABLE ROLE_MST  (ROLE_CD TEXT PRIMARY KEY, ROLE_DESC TEXT);
    CREATE TABLE EMP_MST   (EMP_ID INTEGER PRIMARY KEY, FST_NM TEXT, LST_NM TEXT, ROLE_CD TEXT,
                            MGR_EMP_ID INTEGER, HIRE_DT INTEGER, CNTRY_CD TEXT);
    CREATE TABLE CUST_MST  (CUST_ID INTEGER PRIMARY KEY, FST_NM TEXT, LST_NM TEXT, CO_NM TEXT,
                            CITY TEXT, CNTRY_CD TEXT, REP_EMP_ID INTEGER);
    CREATE TABLE ART_MST   (ART_ID INTEGER PRIMARY KEY, ART_NM TEXT);
    CREATE TABLE ALB_MST   (ALB_ID INTEGER PRIMARY KEY, ALB_TTL TEXT, ART_ID INTEGER);
    CREATE TABLE GNR_MST   (GNR_CD INTEGER PRIMARY KEY, GNR_DESC TEXT);
    CREATE TABLE MAT_MST   (MAT_ID INTEGER PRIMARY KEY, MAT_DESC TEXT, ALB_ID INTEGER, GNR_CD INTEGER,
                            DUR_MS INTEGER, LIST_PRC REAL);
    CREATE TABLE SO_HDR    (DOC_NO INTEGER PRIMARY KEY, DOC_TYP TEXT, REF_DOC_NO INTEGER, CUST_ID INTEGER,
                            DOC_DT INTEGER, BILL_CNTRY_CD TEXT, NET_AMT REAL);
    CREATE TABLE SO_LN     (DOC_NO INTEGER, LN_NO INTEGER, MAT_ID INTEGER, QTY INTEGER, UNIT_PRC REAL,
                            PRIMARY KEY (DOC_NO, LN_NO));
    """)
    dst.executemany("INSERT INTO CNTRY_MST VALUES (?,?)", [(c, n) for n, c in COUNTRY_CODES.items()])
    dst.executemany("INSERT INTO ROLE_MST VALUES (?,?)", [(c, d) for d, c in ROLE_CODES.items()])

    ymd = lambda s: int(s[:10].replace("-", "")) if s else None
    for r in src.execute("SELECT EmployeeId, FirstName, LastName, Title, ReportsTo, HireDate, Country FROM Employee"):
        dst.execute("INSERT INTO EMP_MST VALUES (?,?,?,?,?,?,?)",
                    (r[0], r[1], r[2], ROLE_CODES[r[3]], r[4], ymd(r[5]), COUNTRY_CODES[r[6]]))
    for r in src.execute("SELECT CustomerId, FirstName, LastName, Company, City, Country, SupportRepId FROM Customer"):
        dst.execute("INSERT INTO CUST_MST VALUES (?,?,?,?,?,?,?)",
                    (r[0], r[1], r[2], r[3], r[4], COUNTRY_CODES[r[5]], r[6]))
    dst.executemany("INSERT INTO ART_MST VALUES (?,?)", src.execute("SELECT ArtistId, Name FROM Artist"))
    dst.executemany("INSERT INTO ALB_MST VALUES (?,?,?)", src.execute("SELECT AlbumId, Title, ArtistId FROM Album"))
    dst.executemany("INSERT INTO GNR_MST VALUES (?,?)", src.execute("SELECT GenreId, Name FROM Genre"))
    dst.executemany("INSERT INTO MAT_MST VALUES (?,?,?,?,?,?)", src.execute(
        "SELECT TrackId, Name, AlbumId, GenreId, Milliseconds, UnitPrice FROM Track"))

    invoices = src.execute("SELECT InvoiceId, CustomerId, InvoiceDate, BillingCountry, Total FROM Invoice "
                           "ORDER BY InvoiceId").fetchall()
    next_doc = 900001
    for inv_id, cust, dt, cntry, total in invoices:
        dst.execute("INSERT INTO SO_HDR VALUES (?,?,?,?,?,?,?)",
                    (inv_id, "INV", None, cust, ymd(dt), COUNTRY_CODES[cntry], total))
        lines = src.execute("SELECT TrackId, Quantity, UnitPrice FROM InvoiceLine WHERE InvoiceId = ? "
                            "ORDER BY InvoiceLineId", (inv_id,)).fetchall()
        for n, (trk, qty, prc) in enumerate(lines, 1):
            dst.execute("INSERT INTO SO_LN VALUES (?,?,?,?,?)", (inv_id, n, trk, qty, prc))
        # Every 7th invoice is fully credited (refunded) on the same day.
        if inv_id % 7 == 0:
            dst.execute("INSERT INTO SO_HDR VALUES (?,?,?,?,?,?,?)",
                        (next_doc, "CRN", inv_id, cust, ymd(dt), COUNTRY_CODES[cntry], total))
            for n, (trk, qty, prc) in enumerate(lines, 1):
                dst.execute("INSERT INTO SO_LN VALUES (?,?,?,?,?)", (next_doc, n, trk, qty, prc))
            next_doc += 1
    dst.commit()
    dst.execute("VACUUM")
    dst.close()


if __name__ == "__main__":
    build()
    print("wrote", DST)
