"""Build the frozen Chinook questions from independently computed reference rows."""
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from src.config import CHINOOK_PATH

DATASET = Path(__file__).resolve().with_name("chinook_questions.json")


def build_questions():
    with closing(sqlite3.connect(f"{CHINOOK_PATH.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row

        def table(name):
            return {row[0]: row for row in db.execute(f"SELECT * FROM {name}")}

        albums, artists, tracks, genres = map(table, ("Album", "Artist", "Track", "Genre"))
        customers, invoices, lines = map(table, ("Customer", "Invoice", "InvoiceLine"))
        employees = table("Employee")
        membership = defaultdict(set)
        for playlist, track in db.execute("SELECT PlaylistId, TrackId FROM PlaylistTrack"):
            membership[playlist].add(track)

        cases = []

        def case(topic, question, tables, sql, rows, *, ordered=False, abs_tol=0, choice=None):
            actual = [list(row) for row in db.execute(sql)]
            expected = [list(row) for row in rows]
            from research.benchmark import rows_match
            assert rows_match(actual, expected, ordered, abs_tol), (question, actual, expected)
            cases.append(dict(id=f"Q{len(cases)+1:02}", intent=topic, question=question,
                              tables=tables.split(), expected_sql=sql, expected_result=expected,
                              ordered=ordered, abs_tol=abs_tol, clarification=choice))

        case("retrieval", "Give the title of album number 42.", "Album",
             "SELECT Title FROM Album WHERE AlbumId = 42", [[albums[42]["Title"]]])
        case("retrieval", "Return the track name and its duration in milliseconds for TrackId 1200, in that column order.",
             "Track", "SELECT Name, Milliseconds FROM Track WHERE TrackId = 1200",
             [[tracks[1200]["Name"], tracks[1200]["Milliseconds"]]])
        case("aggregation", "How many invoices have a Brazilian billing address and a total of at least 10?",
             "Invoice", "SELECT COUNT(*) FROM Invoice WHERE BillingCountry = 'Brazil' AND Total >= 10",
             [[sum(i["BillingCountry"] == "Brazil" and i["Total"] >= 10 for i in invoices.values())]])
        track_sizes = [t["Bytes"] for t in tracks.values() if t["Bytes"] is not None and t["UnitPrice"] == .99]
        case("aggregation", "What is the average file size in bytes of tracks priced at 0.99? Return one number.",
             "Track", "SELECT AVG(Bytes) FROM Track WHERE UnitPrice = 0.99",
             [[sum(track_sizes) / len(track_sizes)]], ordered=True, abs_tol=.000001)
        case("ranking", "Return TrackId and duration in milliseconds for the five shortest tracks in the catalog. Sort by duration ascending, breaking ties by TrackId ascending.",
             "Track", "SELECT TrackId, Milliseconds FROM Track ORDER BY Milliseconds, TrackId LIMIT 5",
             sorted(((k, t["Milliseconds"]) for k, t in tracks.items()), key=lambda x: (x[1], x[0]))[:5], ordered=True)
        country_count = Counter(c["Country"] for c in customers.values())
        case("ranking", "Return country and customer count for the four countries with the largest customer counts. Order by count descending, then country alphabetically to break ties.",
             "Customer", "SELECT Country, COUNT(*) FROM Customer GROUP BY Country ORDER BY COUNT(*) DESC, Country LIMIT 4",
             sorted(country_count.items(), key=lambda x: (-x[1], x[0]))[:4], ordered=True)
        case("grouping", "Return the four-digit invoice year as text and number of Canadian-billed invoices in that year, for years with a Canadian-billed invoice.",
             "Invoice", "SELECT strftime('%Y', InvoiceDate), COUNT(*) FROM Invoice WHERE BillingCountry = 'Canada' GROUP BY 1",
             Counter(i["InvoiceDate"][:4] for i in invoices.values() if i["BillingCountry"] == "Canada").items())
        case("grouping", "For media type IDs represented among tracks priced above 0.99, return each media type ID and the number of those tracks.",
             "Track", "SELECT MediaTypeId, COUNT(*) FROM Track WHERE UnitPrice > 0.99 GROUP BY MediaTypeId",
             Counter(t["MediaTypeId"] for t in tracks.values() if t["UnitPrice"] > .99).items())
        case("join", "For TrackId 1000, return its album title, the album artist's name, and the genre name, in that order.",
             "Track Album Artist Genre",
             "SELECT a.Title, r.Name, g.Name FROM Track t JOIN Album a USING(AlbumId) JOIN Artist r USING(ArtistId) JOIN Genre g USING(GenreId) WHERE t.TrackId = 1000",
             [[albums[tracks[1000]["AlbumId"]]["Title"], artists[albums[tracks[1000]["AlbumId"]]["ArtistId"]]["Name"], genres[tracks[1000]["GenreId"]]["Name"]]])
        customer = customers[invoices[25]["CustomerId"]]
        employee = employees[customer["SupportRepId"]]
        case("join", "For invoice number 25, return the customer last name and their support representative's last name, in that order.",
             "Invoice Customer Employee",
             "SELECT c.LastName, e.LastName FROM Invoice i JOIN Customer c USING(CustomerId) JOIN Employee e ON e.EmployeeId = c.SupportRepId WHERE i.InvoiceId = 25",
             [[customer["LastName"], employee["LastName"]]])
        purchased = {line["TrackId"] for line in lines.values()}
        album_tracks = defaultdict(set)
        for track_id, track in tracks.items():
            album_tracks[track["AlbumId"]].add(track_id)
        case("complex", "How many albums have at least one catalog track but have never sold any track on any invoice? Return the number only.",
             "Album Track InvoiceLine",
             "SELECT COUNT(*) FROM Album a WHERE EXISTS (SELECT 1 FROM Track t WHERE t.AlbumId=a.AlbumId) AND NOT EXISTS (SELECT 1 FROM Track t JOIN InvoiceLine l USING(TrackId) WHERE t.AlbumId=a.AlbumId)",
             [[sum(not ids.intersection(purchased) for ids in album_tracks.values())]])
        case("complex", "How many distinct performers have recordings in playlist ID 8? Count the artists credited on the albums containing those recordings.",
             "PlaylistTrack Track Album",
             "SELECT COUNT(DISTINCT a.ArtistId) FROM PlaylistTrack p JOIN Track t USING(TrackId) JOIN Album a USING(AlbumId) WHERE p.PlaylistId=8",
             [[len({albums[tracks[t]["AlbumId"]]["ArtistId"] for t in membership[8]})]])
        clients = Counter(c["SupportRepId"] for c in customers.values())
        case("complex", "Return the employee IDs of support representatives who are tied for the most assigned customers. Include all ties.",
             "Customer", "WITH counts AS (SELECT SupportRepId, COUNT(*) AS n FROM Customer WHERE SupportRepId IS NOT NULL GROUP BY SupportRepId) SELECT SupportRepId FROM counts WHERE n = (SELECT MAX(n) FROM counts)",
             [[e] for e, count in clients.items() if e is not None and count == max(clients.values())])
        sales = Counter()
        for line in lines.values():
            track = tracks[line["TrackId"]]
            sales[track["GenreId"]] += line["Quantity"]
        case("ambiguity", "Which are the top two genres? Return only their names, best first; break ties by their names A to Z.",
             "Genre Track InvoiceLine",
             "SELECT g.Name FROM Genre g JOIN Track t USING(GenreId) JOIN InvoiceLine l USING(TrackId) GROUP BY g.GenreId ORDER BY SUM(l.Quantity) DESC, g.Name LIMIT 2",
             [[genres[g]["Name"]] for g in sorted(sales, key=lambda g: (-sales[g], genres[g]["Name"]))[:2]],
             ordered=True, choice={"select": "units_sold", "options": ["units_sold", "item_revenue"]})
        spend = Counter()
        for invoice in invoices.values():
            spend[invoice["CustomerId"]] += round(invoice["Total"] * 100)
        case("ambiguity", "Who are the top three buyers? Return only CustomerId, best first, with lower IDs first in a tie.",
             "Invoice",
             "SELECT CustomerId FROM Invoice GROUP BY CustomerId ORDER BY ROUND(SUM(Total), 2) DESC, CustomerId LIMIT 3",
             [[c] for c in sorted(spend, key=lambda c: (-spend[c], c))[:3]],
             ordered=True, choice={"select": "customer_spend", "options": ["customer_spend", "receipt_count"]})
        return cases


if __name__ == "__main__":
    questions = build_questions()
    encoded = json.dumps(questions, ensure_ascii=False, indent=2) + "\n"
    if DATASET.exists():
        if DATASET.read_text() != encoded:
            raise SystemExit("Frozen reference file differs from direct and independent checks")
    else:
        DATASET.write_text(encoded)
    print(f"Verified {len(questions)} references")
