# Three files for testing the upload box

The five datasets in `../samples/` are loaded by the sidebar buttons, so they
never go through the file reader. These three do. Drag them into **Or upload
your own** in the app, or point the command-line script at them:

```bash
python scripts/ask.py --file data/test_uploads/college_placements.csv "which branch has the highest average package?"
```

Rebuild them at any time with `python scripts/make_test_uploads.py` -- the
random seed is fixed, so you always get the same three files back.

| File | Rows | Tests |
|---|---|---|
| `college_placements.csv` | 120 | the plain happy path: one clean table, one CSV |
| `library.xlsx` | 20 + 160 | two sheets in one workbook, so questions need a JOIN |
| `cafe_sales_messy.csv` | 180 | messy real-world data, on purpose |

## 1. college_placements.csv

One table, eight columns, nothing hidden. If this file fails, the problem is
the upload path itself, not the data.

Questions to try:

- which branch has the highest average package?  (**Computer, 8.70 LPA**)
- how many students did each company hire?
- what is the average CGPA of students placed above 10 LPA?
- which city has the most offers?

## 2. library.xlsx

Two sheets: `books` (20 titles) and `loans` (160 borrowings). The interesting
questions cannot be answered from one sheet alone, so the agent has to write a
JOIN. About a fifth of the loans have an empty `returned_date`, so "how many
books are still out?" needs a NULL check rather than a count.

Questions to try:

- which genre is borrowed most often?  (**Textbook, 40 loans**)
- who has borrowed the most books?
- how many books are still not returned?
- which author's books are borrowed most?

## 3. cafe_sales_messy.csv

Deliberately dirty, in the four ways real spreadsheets are dirty:

- **Spelling variants.** Five drinks written eighteen different ways between
  them: `Cold Coffee`, `cold coffee`, `COLD COFFEE`, `Cold Coffe`, and
  `Cold  Coffee` with two spaces are all the same drink. Cold coffee is
  **34 bills, 73 cups**. A query that matches only one spelling reports a
  smaller number and sounds just as sure of itself.
- **Three date formats in one column.** `2025-09-25`, `02/10/2025` and
  `20-Sep-2025` all appear in `sold_on`, so it loads as text, not as a date.
- **Currency symbols.** `amount` reads `Rs.240`, so it is text until something
  strips the prefix.
- **Blanks and the string "N/A"** in `quantity`, which is enough to stop the
  whole column being a number. **12 of the 180 rows** are unusable this way,
  and a SUM over the column drops them without saying so.

This file is meant to fail some questions. That is the point of including it:
it is how you show that you know where the limits are, instead of only
demonstrating the cases that work.

Questions to try:

- how many cold coffees were sold?  (**34 bills, 73 cups** -- watch whether
  the agent finds all five spellings, and whether it mentions the rows it
  had to skip)
- what is the total revenue?  (needs `Rs.` and the commas stripped first)
- how many sales were paid by UPI?  (`UPI` and `upi` are both there)
- which staff member served the most customers?  (`Ramesh` has a trailing
  space on some rows)
