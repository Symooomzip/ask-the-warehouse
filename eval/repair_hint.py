"""Turn a SQLite error into a concrete, schema-aware hint for one retry.

A 0.5B model given only "no such column: year" tends to repeat the same query.
Naming the table that owns the column, and the join that reaches it, gives the
model something it can act on. web/app/src/repairHint.js mirrors this file.
"""
from __future__ import annotations

import re

FUNCTION_HINTS = {
    "YEAR": "SQLite has no YEAR() function. Use the dim_date.year column (join dim_date) or strftime('%Y', date).",
    "MONTH": "SQLite has no MONTH() function. Use the dim_date.month column (join dim_date) or strftime('%m', date).",
    "DAY": "SQLite has no DAY() function. Use strftime('%d', date).",
    "QUARTER": "SQLite has no QUARTER() function. Use the dim_date.quarter column (join dim_date).",
    "DATE_FORMAT": "SQLite has no DATE_FORMAT(). Use strftime().",
    "EXTRACT": "SQLite has no EXTRACT(). Use the dim_date columns or strftime().",
    "CONCAT": "SQLite has no CONCAT(). Use the || operator.",
    "NOW": "SQLite has no NOW(). Use date('now').",
    "DATEDIFF": "SQLite has no DATEDIFF(). Use julianday(a) - julianday(b).",
}


def parse_schema(schema: str) -> dict[str, list[str]]:
    tables: dict[str, list[str]] = {}
    schema = re.sub(r"--[^\n]*", "", schema)
    for name, body in re.findall(r"CREATE TABLE\s+(\w+)\s*\((.*?)\);", schema, re.S | re.I):
        columns = []
        for line in body.split(","):
            match = re.match(r"\s*(\w+)\s+\w+", line)
            if match and match.group(1).upper() not in ("PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "CONSTRAINT"):
                columns.append(match.group(1))
        tables[name] = columns
    return tables


def join_path(table: str, tables: dict[str, list[str]]) -> str:
    """How the fact table reaches a dimension: its key column has the same name."""
    if table == "fact_sales" or "fact_sales" not in tables:
        return ""
    key = next((c for c in tables[table] if c.endswith("_id") and c in tables["fact_sales"]), None)
    if not key:
        return ""
    alias = {"dim_customer": "c", "dim_product": "p", "dim_date": "d"}.get(table, table[:1])
    return f" Join it with: JOIN {table} AS {alias} ON {alias}.{key} = s.{key} (where fact_sales AS s)."


def repair_hint(error: str, schema: str) -> str:
    tables = parse_schema(schema)
    column = re.search(r"no such column:\s*([\w.]+)", error)
    if column:
        name = column.group(1).split(".")[-1]
        owners = [t for t, cols in tables.items() if name.lower() in (c.lower() for c in cols)]
        if owners:
            owner = owners[0]
            return f"The column {name} belongs to the table {owner}.{join_path(owner, tables)} Prefix columns with their table alias."
        listing = "; ".join(f"{t}({', '.join(cols)})" for t, cols in tables.items())
        return f"There is no column named {name}. Use only these columns: {listing}."
    function = re.search(r"no such function:\s*(\w+)", error)
    if function:
        return FUNCTION_HINTS.get(function.group(1).upper(),
                                  f"SQLite has no {function.group(1)}() function. Use a built-in SQLite function.")
    if re.search(r"no such table", error):
        return f"Use only these tables: {', '.join(tables)}."
    if "ambiguous column" in error:
        return "Prefix every column with its table alias, for example s.amount or c.city."
    if "more than 100 rows" in error:
        return "Aggregate with GROUP BY or add LIMIT so the result has at most 100 rows."
    return "Write one valid SQLite SELECT query."


def repair_message(schema: str, question: str, error: str) -> str:
    """The retry asks the question again with the hint, without the broken SQL to copy."""
    return (f"Schema:\n{schema}\n\nQuestion: {question}\n\n"
            f"A previous attempt failed in SQLite: {error}\nHint: {repair_hint(error, schema)}")


def repair_messages(system: str, shots: list[dict], schema: str, question: str, error: str) -> list[dict]:
    return [{"role": "system", "content": system}, *shots,
            {"role": "user", "content": repair_message(schema, question, error)}]
