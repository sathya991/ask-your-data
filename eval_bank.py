"""Question bank for the evaluation page.

Each item: an English question, a category, and a reference ("gold") SQL query.
A generated query counts as correct when it returns the same answer as the gold
query (see core.results_match), not when its text matches.
"""

BANK = [
    # --- Simple lookups / counts ---
    {"id": 1, "cat": "Lookup", "q": "How many customers do we have?",
     "sql": "SELECT COUNT(*) FROM Customer"},
    {"id": 2, "cat": "Lookup", "q": "How many tracks are in the catalog?",
     "sql": "SELECT COUNT(*) FROM Track"},
    {"id": 3, "cat": "Lookup", "q": "List all the countries our customers are from.",
     "sql": "SELECT DISTINCT Country FROM Customer"},
    {"id": 4, "cat": "Lookup", "q": "Which employees work as Sales Support Agents?",
     "sql": "SELECT FirstName, LastName FROM Employee WHERE Title = 'Sales Support Agent'"},

    # --- Aggregation ---
    {"id": 5, "cat": "Aggregation", "q": "What is our total revenue across all invoices?",
     "sql": "SELECT ROUND(SUM(Total), 2) FROM Invoice"},
    {"id": 6, "cat": "Aggregation", "q": "What is the average invoice amount?",
     "sql": "SELECT ROUND(AVG(Total), 2) FROM Invoice"},
    {"id": 7, "cat": "Aggregation", "q": "How many customers are there in each country?",
     "sql": "SELECT Country, COUNT(*) FROM Customer GROUP BY Country"},
    {"id": 8, "cat": "Aggregation", "q": "What is the average track length in minutes for each media type?",
     "sql": "SELECT m.Name, ROUND(AVG(t.Milliseconds) / 60000.0, 2) FROM Track t "
            "JOIN MediaType m ON m.MediaTypeId = t.MediaTypeId GROUP BY m.Name"},

    # --- Joins ---
    {"id": 9, "cat": "Join", "q": "How many tracks does each genre have?",
     "sql": "SELECT g.Name, COUNT(*) FROM Track t JOIN Genre g ON g.GenreId = t.GenreId GROUP BY g.Name"},
    {"id": 10, "cat": "Join", "q": "Which artist has the most albums?",
     "sql": "SELECT ar.Name FROM Album al JOIN Artist ar ON ar.ArtistId = al.ArtistId "
            "GROUP BY ar.ArtistId ORDER BY COUNT(*) DESC LIMIT 1"},
    {"id": 11, "cat": "Join", "q": "List the albums by AC/DC.",
     "sql": "SELECT al.Title FROM Album al JOIN Artist ar ON ar.ArtistId = al.ArtistId WHERE ar.Name = 'AC/DC'"},
    {"id": 12, "cat": "Join", "q": "How many customers does each support rep look after? Show the rep's full name.",
     "sql": "SELECT e.FirstName || ' ' || e.LastName, COUNT(*) FROM Customer c "
            "JOIN Employee e ON e.EmployeeId = c.SupportRepId GROUP BY e.EmployeeId"},

    # --- Dates ---
    {"id": 13, "cat": "Dates", "q": "What was total revenue in 2012?",
     "sql": "SELECT ROUND(SUM(Total), 2) FROM Invoice WHERE strftime('%Y', InvoiceDate) = '2012'"},
    {"id": 14, "cat": "Dates", "q": "Show total revenue by year.",
     "sql": "SELECT strftime('%Y', InvoiceDate), ROUND(SUM(Total), 2) FROM Invoice GROUP BY 1"},
    {"id": 15, "cat": "Dates", "q": "How many invoices were issued in March 2011?",
     "sql": "SELECT COUNT(*) FROM Invoice WHERE strftime('%Y-%m', InvoiceDate) = '2011-03'"},
    {"id": 16, "cat": "Dates", "q": "Which month of 2013 had the highest revenue?",
     "sql": "SELECT strftime('%m', InvoiceDate) FROM Invoice WHERE strftime('%Y', InvoiceDate) = '2013' "
            "GROUP BY 1 ORDER BY SUM(Total) DESC LIMIT 1"},

    # --- Ranking / top-N ---
    {"id": 17, "cat": "Ranking", "q": "Who are our top 5 customers by total spend?",
     "sql": "SELECT c.FirstName || ' ' || c.LastName FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId "
            "GROUP BY c.CustomerId ORDER BY SUM(i.Total) DESC LIMIT 5"},
    {"id": 18, "cat": "Ranking", "q": "Which 3 countries bring in the most revenue?",
     "sql": "SELECT BillingCountry FROM Invoice GROUP BY BillingCountry ORDER BY SUM(Total) DESC LIMIT 3"},
    {"id": 19, "cat": "Ranking", "q": "What are the 10 longest tracks?",
     "sql": "SELECT Name FROM Track ORDER BY Milliseconds DESC LIMIT 10"},
    {"id": 20, "cat": "Ranking", "q": "Which genre has sold the most units?",
     "sql": "SELECT g.Name FROM InvoiceLine il JOIN Track t ON t.TrackId = il.TrackId "
            "JOIN Genre g ON g.GenreId = t.GenreId GROUP BY g.GenreId ORDER BY SUM(il.Quantity) DESC LIMIT 1"},

    # --- Multi-step / business definitions ---
    {"id": 21, "cat": "Multi-join", "q": "Which sales support agent generated the most revenue from their customers?",
     "sql": "SELECT e.FirstName || ' ' || e.LastName FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId "
            "JOIN Employee e ON e.EmployeeId = c.SupportRepId GROUP BY e.EmployeeId ORDER BY SUM(i.Total) DESC LIMIT 1"},
    {"id": 22, "cat": "Multi-join", "q": "How much revenue has each artist earned? Show the top 5.",
     "sql": "SELECT ar.Name, ROUND(SUM(il.UnitPrice * il.Quantity), 2) FROM InvoiceLine il "
            "JOIN Track t ON t.TrackId = il.TrackId JOIN Album al ON al.AlbumId = t.AlbumId "
            "JOIN Artist ar ON ar.ArtistId = al.ArtistId GROUP BY ar.ArtistId "
            "ORDER BY SUM(il.UnitPrice * il.Quantity) DESC LIMIT 5"},
    {"id": 23, "cat": "Multi-join", "q": "Which customers have bought Jazz tracks?",
     "sql": "SELECT DISTINCT c.FirstName || ' ' || c.LastName FROM Customer c "
            "JOIN Invoice i ON i.CustomerId = c.CustomerId JOIN InvoiceLine il ON il.InvoiceId = i.InvoiceId "
            "JOIN Track t ON t.TrackId = il.TrackId JOIN Genre g ON g.GenreId = t.GenreId WHERE g.Name = 'Jazz'"},
    {"id": 24, "cat": "Multi-join", "q": "Which playlist has the most tracks?",
     "sql": "SELECT p.Name FROM PlaylistTrack pt JOIN Playlist p ON p.PlaylistId = pt.PlaylistId "
            "GROUP BY p.PlaylistId ORDER BY COUNT(*) DESC LIMIT 1"},

    # --- Filters / HAVING / thresholds ---
    {"id": 25, "cat": "Thresholds", "q": "Which customers have spent more than $45 in total?",
     "sql": "SELECT c.FirstName || ' ' || c.LastName FROM Invoice i JOIN Customer c ON c.CustomerId = i.CustomerId "
            "GROUP BY c.CustomerId HAVING SUM(i.Total) > 45"},
    {"id": 26, "cat": "Thresholds", "q": "Which artists have 10 or more albums?",
     "sql": "SELECT ar.Name FROM Album al JOIN Artist ar ON ar.ArtistId = al.ArtistId "
            "GROUP BY ar.ArtistId HAVING COUNT(*) >= 10"},
    {"id": 27, "cat": "Thresholds", "q": "How many invoices were over $15?",
     "sql": "SELECT COUNT(*) FROM Invoice WHERE Total > 15"},
    {"id": 28, "cat": "Thresholds", "q": "Which genres have an average track price above $0.99?",
     "sql": "SELECT g.Name FROM Track t JOIN Genre g ON g.GenreId = t.GenreId "
            "GROUP BY g.GenreId HAVING AVG(t.UnitPrice) > 0.99"},

    # --- Tricky / easy to get wrong ---
    {"id": 29, "cat": "Tricky", "q": "How many tracks have never been sold?",
     "sql": "SELECT COUNT(*) FROM Track WHERE TrackId NOT IN (SELECT TrackId FROM InvoiceLine)"},
    {"id": 30, "cat": "Tricky", "q": "Who reports directly to the General Manager?",
     "sql": "SELECT e.FirstName || ' ' || e.LastName FROM Employee e WHERE e.ReportsTo = "
            "(SELECT EmployeeId FROM Employee WHERE Title = 'General Manager')"},
]
