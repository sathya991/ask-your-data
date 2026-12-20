"""Question bank for the evaluation page (runs against erp.db).

Each item: an English question, a category, and a reference ("gold") SQL query.
A generated query counts as correct when it returns the same answer as the gold
query (see core.results_match), not when its text matches.

Business rules the questions rely on (documented for the model in core.SCHEMA_NOTES):
  revenue = invoices minus credit notes; fiscal year starts 1 April; dates are YYYYMMDD integers.
"""

NET = "CASE WHEN h.DOC_TYP = 'CRN' THEN -h.NET_AMT ELSE h.NET_AMT END"
NET_LN = "CASE WHEN h.DOC_TYP = 'CRN' THEN -l.QTY ELSE l.QTY END"
NAME = "{a}.FST_NM || ' ' || {a}.LST_NM"

BANK = [
    # --- Lookups that need code tables ---
    {"id": 1, "cat": "Lookup", "q": "How many customers do we have?",
     "sql": "SELECT COUNT(*) FROM CUST_MST"},
    {"id": 2, "cat": "Lookup", "q": "How many customers are based in Germany?",
     "sql": "SELECT COUNT(*) FROM CUST_MST c JOIN CNTRY_MST k ON k.CNTRY_CD = c.CNTRY_CD WHERE k.CNTRY_NM = 'Germany'"},
    {"id": 3, "cat": "Lookup", "q": "Which employees work as Sales Support Agents?",
     "sql": f"SELECT {NAME.format(a='e')} FROM EMP_MST e WHERE e.ROLE_CD = 'SSA'"},
    {"id": 4, "cat": "Lookup", "q": "List the albums by AC/DC.",
     "sql": "SELECT a.ALB_TTL FROM ALB_MST a JOIN ART_MST r ON r.ART_ID = a.ART_ID WHERE r.ART_NM = 'AC/DC'"},

    # --- Revenue rules: credit notes, fiscal year ---
    {"id": 5, "cat": "Revenue rules", "q": "What is our total revenue?",
     "sql": f"SELECT ROUND(SUM({NET}), 2) FROM SO_HDR h"},
    {"id": 6, "cat": "Revenue rules", "q": "What was total revenue in calendar year 2012?",
     "sql": f"SELECT ROUND(SUM({NET}), 2) FROM SO_HDR h WHERE h.DOC_DT BETWEEN 20120101 AND 20121231"},
    {"id": 7, "cat": "Revenue rules", "q": "What was revenue in fiscal year 2012?",
     "sql": f"SELECT ROUND(SUM({NET}), 2) FROM SO_HDR h WHERE h.DOC_DT BETWEEN 20120401 AND 20130331"},
    {"id": 8, "cat": "Revenue rules", "q": "Show revenue by fiscal year.",
     "sql": f"SELECT CASE WHEN (h.DOC_DT / 100) % 100 >= 4 THEN h.DOC_DT / 10000 ELSE h.DOC_DT / 10000 - 1 END, "
            f"ROUND(SUM({NET}), 2) FROM SO_HDR h GROUP BY 1"},
    {"id": 9, "cat": "Revenue rules", "q": "How much have we refunded through credit notes in total?",
     "sql": "SELECT ROUND(SUM(NET_AMT), 2) FROM SO_HDR WHERE DOC_TYP = 'CRN'"},
    {"id": 10, "cat": "Revenue rules", "q": "What percentage of invoiced revenue was later refunded? Round to 1 decimal.",
     "sql": "SELECT ROUND(100.0 * SUM(CASE WHEN DOC_TYP = 'CRN' THEN NET_AMT END) / "
            "SUM(CASE WHEN DOC_TYP = 'INV' THEN NET_AMT END), 1) FROM SO_HDR"},

    # --- Document types and integer dates ---
    {"id": 11, "cat": "Docs & dates", "q": "How many invoices were issued in March 2011?",
     "sql": "SELECT COUNT(*) FROM SO_HDR WHERE DOC_TYP = 'INV' AND DOC_DT BETWEEN 20110301 AND 20110331"},
    {"id": 12, "cat": "Docs & dates", "q": "What is the average invoice amount?",
     "sql": "SELECT ROUND(AVG(NET_AMT), 2) FROM SO_HDR WHERE DOC_TYP = 'INV'"},
    {"id": 13, "cat": "Docs & dates", "q": "How many invoices were issued in Q4 2012 (October to December)?",
     "sql": "SELECT COUNT(*) FROM SO_HDR WHERE DOC_TYP = 'INV' AND DOC_DT BETWEEN 20121001 AND 20121231"},
    {"id": 14, "cat": "Docs & dates", "q": "Which month of 2013 had the highest revenue? Answer as YYYY-MM.",
     "sql": f"SELECT substr(h.DOC_DT, 1, 4) || '-' || substr(h.DOC_DT, 5, 2) FROM SO_HDR h "
            f"WHERE h.DOC_DT BETWEEN 20130101 AND 20131231 GROUP BY 1 ORDER BY SUM({NET}) DESC LIMIT 1"},
    {"id": 15, "cat": "Docs & dates", "q": "Which employees were hired in 2003?",
     "sql": f"SELECT {NAME.format(a='e')} FROM EMP_MST e WHERE e.HIRE_DT BETWEEN 20030101 AND 20031231"},

    # --- Customers and geography ---
    {"id": 16, "cat": "Customers", "q": "Which 3 countries bring in the most revenue?",
     "sql": f"SELECT k.CNTRY_NM FROM SO_HDR h JOIN CNTRY_MST k ON k.CNTRY_CD = h.BILL_CNTRY_CD "
            f"GROUP BY k.CNTRY_NM ORDER BY SUM({NET}) DESC LIMIT 3"},
    {"id": 17, "cat": "Customers", "q": "How many customers are there in each country?",
     "sql": "SELECT k.CNTRY_NM, COUNT(*) FROM CUST_MST c JOIN CNTRY_MST k ON k.CNTRY_CD = c.CNTRY_CD GROUP BY k.CNTRY_NM"},
    {"id": 18, "cat": "Customers", "q": "Who are our top 5 customers by total spend?",
     "sql": f"SELECT {NAME.format(a='c')} FROM SO_HDR h JOIN CUST_MST c ON c.CUST_ID = h.CUST_ID "
            f"GROUP BY c.CUST_ID ORDER BY SUM({NET}) DESC LIMIT 5"},
    {"id": 19, "cat": "Customers", "q": "Which customers have spent more than $40 in total?",
     "sql": f"SELECT {NAME.format(a='c')} FROM SO_HDR h JOIN CUST_MST c ON c.CUST_ID = h.CUST_ID "
            f"GROUP BY c.CUST_ID HAVING SUM({NET}) > 40"},
    {"id": 20, "cat": "Customers", "q": "How many customers have received at least one credit note?",
     "sql": "SELECT COUNT(DISTINCT CUST_ID) FROM SO_HDR WHERE DOC_TYP = 'CRN'"},

    # --- Products ---
    {"id": 21, "cat": "Products", "q": "How many tracks does each genre have?",
     "sql": "SELECT g.GNR_DESC, COUNT(*) FROM MAT_MST m JOIN GNR_MST g ON g.GNR_CD = m.GNR_CD GROUP BY g.GNR_DESC"},
    {"id": 22, "cat": "Products", "q": "Which genre has sold the most units?",
     "sql": f"SELECT g.GNR_DESC FROM SO_LN l JOIN SO_HDR h ON h.DOC_NO = l.DOC_NO JOIN MAT_MST m ON m.MAT_ID = l.MAT_ID "
            f"JOIN GNR_MST g ON g.GNR_CD = m.GNR_CD GROUP BY g.GNR_CD ORDER BY SUM({NET_LN}) DESC LIMIT 1"},
    {"id": 23, "cat": "Products", "q": "Which 5 artists have earned the most revenue?",
     "sql": f"SELECT r.ART_NM FROM SO_LN l JOIN SO_HDR h ON h.DOC_NO = l.DOC_NO JOIN MAT_MST m ON m.MAT_ID = l.MAT_ID "
            f"JOIN ALB_MST a ON a.ALB_ID = m.ALB_ID JOIN ART_MST r ON r.ART_ID = a.ART_ID GROUP BY r.ART_ID "
            f"ORDER BY SUM(({NET_LN}) * l.UNIT_PRC) DESC LIMIT 5"},
    {"id": 24, "cat": "Products", "q": "What are the 10 longest tracks?",
     "sql": "SELECT MAT_DESC FROM MAT_MST ORDER BY DUR_MS DESC LIMIT 10"},
    {"id": 25, "cat": "Products", "q": "How many tracks have never been sold?",
     "sql": "SELECT COUNT(*) FROM MAT_MST WHERE MAT_ID NOT IN "
            "(SELECT l.MAT_ID FROM SO_LN l JOIN SO_HDR h ON h.DOC_NO = l.DOC_NO WHERE h.DOC_TYP = 'INV')"},
    {"id": 26, "cat": "Products", "q": "Which artist has the most albums?",
     "sql": "SELECT r.ART_NM FROM ALB_MST a JOIN ART_MST r ON r.ART_ID = a.ART_ID GROUP BY r.ART_ID "
            "ORDER BY COUNT(*) DESC LIMIT 1"},

    # --- Staff ---
    {"id": 27, "cat": "Staff", "q": "How many customers does each support rep look after?",
     "sql": f"SELECT {NAME.format(a='e')}, COUNT(*) FROM CUST_MST c JOIN EMP_MST e ON e.EMP_ID = c.REP_EMP_ID "
            f"GROUP BY e.EMP_ID"},
    {"id": 28, "cat": "Staff", "q": "Which sales support agent generated the most revenue from their customers?",
     "sql": f"SELECT {NAME.format(a='e')} FROM SO_HDR h JOIN CUST_MST c ON c.CUST_ID = h.CUST_ID "
            f"JOIN EMP_MST e ON e.EMP_ID = c.REP_EMP_ID GROUP BY e.EMP_ID ORDER BY SUM({NET}) DESC LIMIT 1"},
    {"id": 29, "cat": "Staff", "q": "Who reports directly to the General Manager?",
     "sql": f"SELECT {NAME.format(a='e')} FROM EMP_MST e WHERE e.MGR_EMP_ID = "
            f"(SELECT EMP_ID FROM EMP_MST WHERE ROLE_CD = 'GM')"},
    {"id": 30, "cat": "Staff", "q": "What was the revenue from customers in Brazil in fiscal year 2011?",
     "sql": f"SELECT ROUND(SUM({NET}), 2) FROM SO_HDR h JOIN CUST_MST c ON c.CUST_ID = h.CUST_ID "
            f"WHERE c.CNTRY_CD = 'BR' AND h.DOC_DT BETWEEN 20110401 AND 20120331"},
]
