"""
Build three small files for testing the *upload* path of DataPilot.

The five datasets in data/samples/ are loaded by the sidebar buttons. These
three are different: they exist to be dragged into the upload box, so that
the file reader, the schema builder and the agent are all exercised on data
the project has never seen.

Each file tests something different:

  1. college_placements.csv   clean single table      -- the happy path
  2. library.xlsx             two sheets              -- forces a JOIN
  3. cafe_sales_messy.csv     deliberately dirty      -- spelling variants,
                                                         mixed date formats,
                                                         currency symbols,
                                                         blanks and "N/A"

The random seed is fixed, so re-running this script reproduces the exact
same three files.

    python scripts/make_test_uploads.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

RNG = np.random.default_rng(7)
OUT = Path(__file__).resolve().parent.parent / "data" / "test_uploads"


# --------------------------------------------------------------------------
# 1. A clean single table. Nothing tricky: if this one fails, the upload
#    path itself is broken, not the data.
# --------------------------------------------------------------------------
def make_placements() -> pd.DataFrame:
    branches = ["Computer", "IT", "Electronics", "Mechanical", "Civil"]
    companies = ["Infosys", "TCS", "Wipro", "Zoho", "Persistent",
                 "Capgemini", "Accenture", "Deloitte"]
    cities = ["Pune", "Bengaluru", "Hyderabad", "Mumbai", "Chennai"]
    first = ["Aarav", "Diya", "Rohan", "Sneha", "Kabir", "Ananya", "Vihaan",
             "Isha", "Arjun", "Meera", "Rahul", "Nisha", "Omkar", "Priya"]
    last = ["Patil", "Sharma", "Joshi", "Desai", "Iyer", "Kulkarni",
            "Nair", "Gupta", "Shah", "Rao"]

    n = 120
    rows = []
    for i in range(n):
        branch = RNG.choice(branches)
        # Computer and IT get the better packages, so questions about
        # "which branch pays most" have a real answer to find.
        base = {"Computer": 8.5, "IT": 7.8, "Electronics": 6.2,
                "Mechanical": 5.4, "Civil": 4.9}[branch]
        rows.append({
            "student_id": f"S{2025000 + i}",
            "name": f"{RNG.choice(first)} {RNG.choice(last)}",
            "branch": branch,
            "cgpa": round(float(RNG.normal(7.6, 0.8)), 2),
            "company": RNG.choice(companies),
            "package_lpa": round(float(RNG.normal(base, 1.6)), 2),
            "offer_date": pd.Timestamp("2025-08-01")
                          + pd.Timedelta(days=int(RNG.integers(0, 150))),
            "city": RNG.choice(cities),
        })
    df = pd.DataFrame(rows)
    df["cgpa"] = df["cgpa"].clip(5.0, 10.0)
    df["package_lpa"] = df["package_lpa"].clip(3.0, 24.0).round(2)
    df["offer_date"] = df["offer_date"].dt.strftime("%Y-%m-%d")
    return df


# --------------------------------------------------------------------------
# 2. Two sheets in one workbook. Most interesting questions ("who borrowed
#    the most books?", "which genre is most popular?") cannot be answered
#    from one sheet alone, so the agent has to write a JOIN.
# --------------------------------------------------------------------------
def make_library() -> tuple[pd.DataFrame, pd.DataFrame]:
    titles = [
        ("The Palace of Illusions", "Chitra Divakaruni", "Fiction"),
        ("Train to Pakistan", "Khushwant Singh", "Fiction"),
        ("The White Tiger", "Aravind Adiga", "Fiction"),
        ("Midnight's Children", "Salman Rushdie", "Fiction"),
        ("Wings of Fire", "A P J Abdul Kalam", "Biography"),
        ("Playing It My Way", "Sachin Tendulkar", "Biography"),
        ("India After Gandhi", "Ramachandra Guha", "History"),
        ("The Discovery of India", "Jawaharlal Nehru", "History"),
        ("Introduction to Algorithms", "Thomas Cormen", "Textbook"),
        ("Clean Code", "Robert Martin", "Textbook"),
        ("Operating System Concepts", "Abraham Silberschatz", "Textbook"),
        ("Database System Concepts", "Abraham Silberschatz", "Textbook"),
        ("Sapiens", "Yuval Noah Harari", "History"),
        ("Thinking, Fast and Slow", "Daniel Kahneman", "Psychology"),
        ("Atomic Habits", "James Clear", "Self-help"),
        ("The Alchemist", "Paulo Coelho", "Fiction"),
        ("Ikigai", "Hector Garcia", "Self-help"),
        ("A Brief History of Time", "Stephen Hawking", "Science"),
        ("Cosmos", "Carl Sagan", "Science"),
        ("The Selfish Gene", "Richard Dawkins", "Science"),
    ]
    books = pd.DataFrame([
        {"book_id": 100 + i, "title": t, "author": a, "genre": g,
         "copies_owned": int(RNG.integers(1, 6)),
         "shelf": f"{g[0]}-{RNG.integers(1, 9)}"}
        for i, (t, a, g) in enumerate(titles)
    ])

    members = ["Aditi Rane", "Kunal Mehta", "Farah Khan", "Sagar Bhosale",
               "Tanvi Pillai", "Imran Qureshi", "Neha Chavan", "Varun Dubey"]
    loans = []
    for i in range(160):
        issued = pd.Timestamp("2025-06-01") + pd.Timedelta(
            days=int(RNG.integers(0, 200)))
        # About a fifth of the loans are still out, so "how many books are
        # currently borrowed?" has a real answer and needs a NULL check.
        returned = ("" if RNG.random() < 0.2
                    else (issued + pd.Timedelta(days=int(RNG.integers(3, 40))))
                    .strftime("%Y-%m-%d"))
        loans.append({
            "loan_id": 9000 + i,
            "book_id": int(RNG.choice(books["book_id"])),
            "member_name": RNG.choice(members),
            "issued_date": issued.strftime("%Y-%m-%d"),
            "returned_date": returned,
        })
    return books, pd.DataFrame(loans)


# --------------------------------------------------------------------------
# 3. Deliberately messy, in the four ways real spreadsheets are messy.
#    This file is meant to FAIL some questions. That is the point: it is
#    how you show an examiner that you know where the limits are.
# --------------------------------------------------------------------------
def make_messy_cafe() -> pd.DataFrame:
    # The same five drinks, written eight different ways between them.
    variants = {
        "Cold Coffee": ["Cold Coffee", "cold coffee", "COLD COFFEE",
                        "Cold Coffe", "Cold  Coffee"],
        "Masala Chai": ["Masala Chai", "masala chai", "Masala Tea",
                        "Masala-Chai"],
        "Cappuccino": ["Cappuccino", "cappuccino", "Capuccino"],
        "Green Tea": ["Green Tea", "green tea", "Grean Tea"],
        "Filter Coffee": ["Filter Coffee", "filter coffee", "Filter Kaapi"],
    }
    price = {"Cold Coffee": 120, "Masala Chai": 40, "Cappuccino": 150,
             "Green Tea": 60, "Filter Coffee": 70}
    staff = ["Ramesh", "Sunita", "Ramesh ", "sunita", "Akash"]

    rows = []
    for i in range(180):
        true_item = RNG.choice(list(variants))
        written = RNG.choice(variants[true_item])
        day = pd.Timestamp("2025-09-01") + pd.Timedelta(
            days=int(RNG.integers(0, 60)))
        # Three different date formats in one column.
        fmt = RNG.choice(["%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y"])
        qty = int(RNG.integers(1, 5))
        rows.append({
            "bill_no": f"B{1000 + i}",
            "sold_on": day.strftime(fmt),
            "item": written,
            # Quantity is blank on some rows and the string "N/A" on others,
            # which is enough to make the whole column text instead of number.
            "quantity": "" if RNG.random() < 0.05
                        else ("N/A" if RNG.random() < 0.03 else str(qty)),
            # Price carries a currency symbol and thousands commas, so it is
            # text too until something strips them.
            "amount": f"Rs.{price[true_item] * qty:,}",
            "paid_by": RNG.choice(["Cash", "UPI", "Card", "upi", "CASH"]),
            "served_by": RNG.choice(staff),
        })
    return pd.DataFrame(rows)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    placements = make_placements()
    placements.to_csv(OUT / "college_placements.csv", index=False)

    books, loans = make_library()
    with pd.ExcelWriter(OUT / "library.xlsx", engine="openpyxl") as writer:
        books.to_excel(writer, sheet_name="books", index=False)
        loans.to_excel(writer, sheet_name="loans", index=False)

    cafe = make_messy_cafe()
    cafe.to_csv(OUT / "cafe_sales_messy.csv", index=False)

    for f in sorted(OUT.iterdir()):
        print(f"{f.name:28} {f.stat().st_size / 1024:6.1f} KB")


if __name__ == "__main__":
    main()
