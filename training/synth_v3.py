"""Generate the v3 text-to-SQL training set: many invented schemas, composed questions.

What changed from synth_star.py (v2) and why:
- v2 had six fixed training schemas, so a model could memorise them. Here each
  domain is rebuilt in many variants: table and column names, key style, column
  order, missing or extra columns, comments, a date table or a plain date column.
- v2 had about two wordings per fixed template. Here a question is composed from a
  metric, a grouping, filters and an order, each with several phrasings.

Leakage rules (checked at the end of the run):
- no table of the sales warehouse and no holdout question appears in the data;
- two whole domains are only used for dev, so dev measures transfer to new schemas.
The analytic question shapes (rankings, shares, running totals...) are common BI
patterns and do overlap with the holdout's. docs/evaluation.md says so.

Every query is executed. It is kept if it returns 1 to 100 rows, a non-null value,
and, for rankings, no tie at the cut-off (a tie would make two answers correct).
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import json
from pathlib import Path
import random
import re
import sqlite3
import unicodedata

from domains_v3 import DEV, DOMAINS, PERSON

ROOT = Path(__file__).resolve().parents[1]
SYSTEM = (
    "Translate the user's question into one read-only SQLite SELECT query. "
    "Use only the listed tables and columns. Return SQL only, without markdown or explanation."
)
YEARS = (2022, 2023, 2024, 2025)
MONTH_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
            "September", "October", "November", "December"]
MONTH_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
            "septembre", "octobre", "novembre", "décembre"]
NUM_EN = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 10: "ten"}
NUM_FR = {2: "deux", 3: "trois", 4: "quatre", 5: "cinq", 6: "six", 7: "sept", 8: "huit", 10: "dix"}
RATES = {"scrap_rate", "scroll_depth", "peak_kw"}  # adding these up means nothing
FEMININE_L = {"équipe", "assurance", "aile", "émission", "exposition", "eau", "année"}
FIRST = "Amal Bruno Chloe Driss Elena Farid Gita Hugo Ines Jonas Karim Lina Marco Nadia Omar Paula Rania Samir Tara Youssef".split()
LAST = "Alami Bernard Costa Dubois Evans Ferrari Garcia Haddad Idrissi Jansen Keller Lopez Moreau Naciri Oliveira Petit".split()
WORD_A = "Amber Blue Crimson Golden Green Hidden Ivory Little Old Quiet Red Silver Stone Summer White Winter Wild Bright".split()
WORD_B = "Anchor Bridge Cedar Delta Falcon Garden Harbor Island Lantern Maple Meadow Orchard River Summit Tower Valley".split()


# ---------------------------------------------------------------- French helpers
def bare(noun: str) -> str:
    return re.sub(r"^(les |le |la |l')", "", noun)


def de(noun: str) -> str:
    for start, new in (("les ", "des "), ("le ", "du ")):
        if noun.startswith(start):
            return new + noun[len(start):]
    return "de " + noun


def to(noun: str) -> str:
    return "au " + noun[3:] if noun.startswith("le ") else "aux " + noun[4:] if noun.startswith("les ") else "à " + noun


def feminine(noun: str) -> bool:
    return noun.startswith("la ") or (noun.startswith("l'") and bare(noun).split()[0] in FEMININE_L)


def quel(noun: str, plural: bool = False) -> str:
    return ("Quelle" if feminine(noun) else "Quel") + ("s" if plural else "")


def d_(word: str) -> str:
    return ("d'" if word[0].lower() in "aeiouéèêhœ" else "de ") + word


def plural_fr(noun: str) -> str:
    head, *rest = bare(noun).split()
    head += "" if head[-1] in "sx" else "x" if head.endswith("eau") else "s"
    return " ".join([head, *rest])


# ---------------------------------------------------------------- one schema variant
class Skip(Exception):
    """This combination is not possible on this schema."""


class Warehouse:
    """One invented schema with data, and the SQL fragments that reach its columns."""

    def __init__(self, domain: dict, rng: random.Random):
        self.domain = domain
        r = rng
        prefix = r.choice([("dim_", "fact_"), ("dim_", "fact_"), ("", ""), ("", "fact_"), ("d_", "f_")])
        plural_dims = prefix[0] == "" and r.random() < 0.6
        self.fact = prefix[1] + domain["stem"]
        self.fact_key = domain["key"]
        self.measures = list(domain["measures"])
        if len(self.measures) > 2 and r.random() < 0.5:
            self.measures.remove(r.choice(self.measures))
        r.shuffle(self.measures)
        plain_id = r.random() < 0.12
        used = {"d"}
        self.fa = self._alias(domain["stem"], used)
        self.dims = []
        for base in domain["dims"]:
            dim, stem = dict(base), base["stem"]
            dim["table"] = prefix[0] + (stem + "s" if plural_dims and not stem.endswith("s") else stem)
            dim["fk"] = stem + "_id"
            dim["key"] = "id" if plain_id else dim["fk"]
            dim["alias"] = self._alias(stem, used)
            dim["cats"] = list(base["cats"])
            r.shuffle(dim["cats"])
            if len(dim["cats"]) > 1 and r.random() < 0.25:
                dim["cats"].pop()
            if dim["num"] and r.random() < 0.12:
                dim["num"] = None
            if dim["since"] and r.random() < 0.15:
                dim["since"] = None
            self.dims.append(dim)
        self.star = r.random() < 0.82
        self.cols = {"year": "year", "quarter": "quarter", "month": "month", "weekday": "day_of_week", "weekend": "is_weekend"}
        if self.star:
            self.date_table = r.choice(["dim_date", "dim_date", "dim_calendar", "dim_day", "calendar", "dates"])
            self.date_key = r.choice(["date_id", "date_id", "date_key", "day_id", "calendar_id"])
            self.date_col = r.choice(["date", "full_date", "day_date", "calendar_date"])
            if r.random() < 0.3:
                self.cols.update(r.choice([{"weekday": "weekday_name"}, {"month": "month_number"},
                                           {"year": "year_number", "month": "month_number"}, {"weekend": "weekend_flag"}]))
        else:
            self.date_col = r.choice(["date", "created_at", "event_date", "day"])
        self._create(r)

    @staticmethod
    def _alias(stem: str, used: set) -> str:
        for size in (1, 2, 3, 4):
            alias = stem[:size]
            if alias not in used and alias not in ("as", "is", "in", "or", "on", "to", "by", "do"):
                used.add(alias)
                return alias
        raise ValueError(stem)

    def _create(self, r: random.Random) -> None:
        aligned, comments = r.random() < 0.4, r.random() < 0.35
        tables = []
        for dim in self.dims:
            rest = [(x["col"], "TEXT NOT NULL", "") for x in dim["cats"]]
            if dim["num"]:
                rest.append((dim["num"]["col"], dim["num"]["kind"] + " NOT NULL", ""))
            if dim["since"]:
                rest.append((dim["since"][0], "TEXT NOT NULL", "yyyy-mm-dd"))
            if r.random() < 0.2:
                rest.append((r.choice(["notes", "email", "external_ref"]), "TEXT", ""))
            if r.random() < 0.5:
                r.shuffle(rest)
            dim["columns"] = [(dim["key"], "INTEGER PRIMARY KEY", ""), (dim["label"], "TEXT NOT NULL", "")] + rest
            tables.append((dim["table"], dim["columns"]))
        fact = [(self.fact_key, "INTEGER PRIMARY KEY", "")]
        fact += [(x["fk"], f"INTEGER NOT NULL REFERENCES {x['table']}({x['key']})", "") for x in self.dims]
        if self.star:
            date_columns = [(self.date_key, "INTEGER PRIMARY KEY", "yyyymmdd"), (self.date_col, "TEXT NOT NULL", "yyyy-mm-dd"),
                            (self.cols["year"], "INTEGER NOT NULL", ""), (self.cols["quarter"], "INTEGER NOT NULL", "1 to 4"),
                            (self.cols["month"], "INTEGER NOT NULL", "1 to 12"), ("month_name", "TEXT NOT NULL", ""),
                            (self.cols["weekday"], "TEXT NOT NULL", ""), (self.cols["weekend"], "INTEGER NOT NULL", "1 = Saturday or Sunday")]
            tables.append((self.date_table, date_columns))
            fact.append((self.date_key, f"INTEGER NOT NULL REFERENCES {self.date_table}({self.date_key})", ""))
        else:
            fact.append((self.date_col, "TEXT NOT NULL", "yyyy-mm-dd"))
        fact += [(x["col"], x["kind"] + " NOT NULL", "fraction" if x["hi"] <= 1 else "") for x in self.measures]
        self.fact_columns = fact
        tables.append((self.fact, fact))
        r.shuffle(tables)
        ddl = []
        for name, columns in tables:
            width = max(len(x[0]) for x in columns) if aligned else 0
            lines = []
            for i, (col, kind, note) in enumerate(columns):
                line = f"    {col.ljust(width)} {kind}" + ("," if i < len(columns) - 1 else "")
                lines.append(line + (f"  -- {note}" if comments and note else ""))
            ddl.append(f"CREATE TABLE {name} (\n" + "\n".join(lines) + "\n);")
        self.schema = "\n".join(ddl)
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(self.schema)
        self._fill(r)

    def _insert(self, table: str, rows: list) -> None:
        self.db.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)

    def _fill(self, r: random.Random) -> None:
        def number(x):
            return round(r.uniform(x["lo"], x["hi"]), 2) if x["kind"] == "REAL" else r.randint(x["lo"], x["hi"])

        for dim in self.dims:
            names, rows = set(), []
            for i in range(1, dim["size"] + 1):
                for _ in range(60):
                    name = (f"{r.choice(FIRST)} {r.choice(LAST)}" if dim["style"] == PERSON
                            else dim["style"].format(a=r.choice(WORD_A), b=r.choice(WORD_B)))
                    if name not in names:
                        break
                else:
                    name += f" {i}"
                names.add(name)
                values = {dim["key"]: i, dim["label"]: name}
                for x in dim["cats"]:  # uneven categories, so "the most common" has an answer
                    values[x["col"]] = r.choices(x["values"], range(len(x["values"]) + 1, 1, -1))[0]
                if dim["num"]:
                    values[dim["num"]["col"]] = number(dim["num"])
                if dim["since"]:
                    values[dim["since"][0]] = (dt.date(2022, 1, 1) + dt.timedelta(days=r.randint(0, 1300))).isoformat()
                rows.append([values.get(x[0]) for x in dim["columns"]])
            dim["names"] = sorted(names)
            self._insert(dim["table"], rows)
        days = [dt.date(2022, 1, 1) + dt.timedelta(days=i) for i in range(1461)]
        if self.star:
            self._insert(self.date_table, [
                (int(x.strftime("%Y%m%d")), x.isoformat(), x.year, (x.month - 1) // 3 + 1, x.month, MONTH_EN[x.month - 1],
                 x.strftime("%A"), int(x.weekday() >= 5)) for x in days])
        weights = {x["table"]: [r.random() ** 3 for _ in range(x["size"])] for x in self.dims}
        rows = []
        for i in range(1, 2401):
            day, values = r.choice(days), {self.fact_key: i}
            for dim in self.dims:
                values[dim["fk"]] = r.choices(range(1, dim["size"] + 1), weights[dim["table"]])[0]
            if self.star:
                values[self.date_key] = int(day.strftime("%Y%m%d"))
            else:
                values[self.date_col] = day.isoformat()
            for x in self.measures:
                values[x["col"]] = number(x)
            rows.append([values[x[0]] for x in self.fact_columns])
        self._insert(self.fact, rows)
        self.db.commit()

    # -- SQL fragments
    def part(self, name: str) -> str:
        if self.star:
            return "d." + self.cols[name]
        x = f"{self.fa}.{self.date_col}"
        return {"year": f"CAST(strftime('%Y', {x}) AS INTEGER)", "month": f"CAST(strftime('%m', {x}) AS INTEGER)",
                "quarter": f"(CAST(strftime('%m', {x}) AS INTEGER) + 2) / 3"}[name]

    def is_weekend(self) -> str:
        return f"d.{self.cols['weekend']} = 1" if self.star else f"strftime('%w', {self.fa}.{self.date_col}) IN ('0', '6')"

    def source(self, needs: set) -> str:
        text = f"FROM {self.fact} AS {self.fa}"
        for dim in self.dims:
            if dim["stem"] in needs:
                text += f" JOIN {dim['table']} AS {dim['alias']} ON {dim['alias']}.{dim['key']} = {self.fa}.{dim['fk']}"
        if "date" in needs and self.star:
            text += f" JOIN {self.date_table} AS d ON d.{self.date_key} = {self.fa}.{self.date_key}"
        return text


EMPTY = {"where": [], "en": "", "fr": "", "needs": set(), "cols": set()}


def clause(f: dict) -> str:
    return " WHERE " + " AND ".join(f["where"]) if f["where"] else ""


def is_plain(expression: str) -> bool:
    return bool(re.fullmatch(r"\w+\.\w+", expression))


# ---------------------------------------------------------------- questions
class Composer:
    def __init__(self, w: Warehouse, rng: random.Random):
        self.w, self.r, self.dom = w, rng, w.domain

    def metric(self, kinds=("sum", "sum", "sum", "count", "count", "avg", "avg", "distinct", "max", "min")) -> dict:
        """What is measured. raw: unrounded SQL, expr: as shown. short_*: the noun without "total"."""
        kind, w, o = self.r.choice(kinds), self.w, self.dom
        if kind == "count":
            return {"kind": kind, "expr": "COUNT(*)", "raw": "COUNT(*)", "alias": o["en"].split()[-1].replace("-", "_") + "_count",
                    "en": f"number of {o['en_pl']}", "fr": f"le nombre {d_(o['fr_pl'])}", "short_en": o["en_pl"], "short_fr": "les " + o["fr_pl"]}
        if kind == "distinct":
            x, word = self.r.choice(w.dims), self.r.choice(["distinct", "different", "unique"])
            e = f"COUNT(DISTINCT {w.fa}.{x['fk']})"
            adjective = ("différent" if word == "different" else "distinct") + ("es" if feminine(x["fr"]) else "s")
            return {"kind": kind, "expr": e, "raw": e, "alias": x["stem"] + "_count", "en": f"number of {word} {x['en_pl']}",
                    "fr": f"le nombre {d_(x['fr_pl'])} {adjective}", "short_en": None, "short_fr": None, "dim": x}
        options = [x for x in w.measures if kind != "sum" or x["col"] not in RATES]
        if not options:
            raise Skip
        x = self.r.choice(options)
        col = f"{w.fa}.{x['col']}"
        if kind == "sum":
            raw = f"SUM({col})"
            return {"kind": kind, "expr": f"ROUND({raw}, 2)" if x["kind"] == "REAL" else raw, "raw": raw, "alias": "total_" + x["col"], "col": col,
                    "en": "total " + x["en"], "fr": "le total " + de(x["fr"]), "short_en": x["en"], "short_fr": x["fr"]}
        if kind == "avg":
            return {"kind": kind, "expr": f"ROUND(AVG({col}), {4 if x['hi'] <= 1 else 2})", "raw": f"AVG({col})", "alias": "average_" + x["col"],
                    "en": self.r.choice(["average ", "average ", "mean "]) + x["en_one"], "fr": "la moyenne " + de(x["fr"]), "short_en": None, "short_fr": None}
        words = {"max": ["highest ", "largest single ", "maximum "], "min": ["lowest ", "smallest ", "minimum "]}[kind]
        return {"kind": kind, "expr": f"{kind.upper()}({col})", "raw": f"{kind.upper()}({col})", "alias": f"{kind}_{x['col']}",
                "en": self.r.choice(words) + x["en_one"], "fr": {"max": "le maximum ", "min": "le minimum "}[kind] + de(x["fr"]),
                "short_en": None, "short_fr": None}

    def time_filter(self, kinds=("year", "year", "year", "year", "quarter", "month")) -> dict:
        w, r = self.w, self.r
        kind, y = r.choice(kinds), r.choice(YEARS)
        where = [f"{w.part('year')} = {y}"]
        if kind == "year":
            en, fr = r.choice([f"in {y}", f"in {y}", f"for {y}", f"during {y}"]), r.choice([f"en {y}", f"en {y}", f"pour {y}", f"durant {y}"])
        elif kind == "quarter":
            q = r.randint(1, 4)
            where.append(f"{w.part('quarter')} = {q}")
            en = r.choice([f"in the {['first', 'second', 'third', 'fourth'][q - 1]} quarter of {y}", f"in Q{q} {y}"])
            fr = r.choice([f"au {['premier', 'deuxième', 'troisième', 'quatrième'][q - 1]} trimestre {y}", f"au T{q} {y}"])
        elif kind == "month":
            k = r.randint(1, 12)
            where.append(f"{w.part('month')} = {k}")
            en, fr = f"in {MONTH_EN[k - 1]} {y}", f"en {MONTH_FR[k - 1]} {y}"
        elif kind == "since":
            where, en, fr = [f"{w.part('year')} >= {y}"], f"since {y}", f"depuis {y}"
        else:
            a, b = sorted(r.sample(YEARS, 2))
            where, en, fr = [f"{w.part('year')} BETWEEN {a} AND {b}"], f"from {a} to {b}", f"de {a} à {b}"
        return {"where": where, "en": " " + en, "fr": " " + fr, "needs": {"date"}, "cols": set()}

    def cat(self, exclude=()) -> tuple[dict, dict]:
        options = [(x, k) for x in self.w.dims for k in x["cats"] if k["col"] not in exclude]
        if not options:
            raise Skip
        return self.r.choice(options)

    def threshold(self) -> tuple[str, str, str]:
        x, r = self.r.choice(self.w.measures), self.r
        v = x["lo"] + (x["hi"] - x["lo"]) * r.choice([.2, .3, .4, .5, .6, .75])
        v = round(v, 2) if x["hi"] <= 1 else int(v)
        least, fr_v = r.random() < 0.5, str(v).replace(".", ",")
        many = x["fr"].startswith("les ")
        verb = (("atteignent" if many else "atteint") + " au moins") if least else ("dépassent" if many else "dépasse")
        return (f"{self.w.fa}.{x['col']} {'>=' if least else '>'} {v}", f"with a {x['en_one']} {'of at least' if least else 'above'} {v}",
                f"où {x['fr']} {verb} {fr_v}")

    def other_filter(self, exclude, metric) -> dict:
        w, r = self.w, self.r
        kind = r.choice(["cat", "cat", "cat", "cat", "weekend", "above", "name"])
        if kind == "weekend":
            return {"where": [w.is_weekend()], "en": r.choice([" on weekends", " on a weekend"]), "fr": " le week-end", "needs": {"date"}, "cols": set()}
        if kind == "above" and metric["kind"] in ("count", "distinct"):
            test, en, fr = self.threshold()
            return {"where": [test], "en": " " + en, "fr": " " + fr, "needs": set(), "cols": set()}
        if kind == "name":
            x = r.choice(w.dims)
            if x["stem"] in exclude:
                raise Skip
            v = r.choice(x["names"])
            return {"where": [f"{x['alias']}.{x['label']} = '{v}'"], "en": r.choice([f" for {v}", f" for the {x['en']} {v}"]),
                    "fr": r.choice([f" pour {v}", f" pour {x['fr']} {v}"]), "needs": {x["stem"]}, "cols": set()}
        x, k = self.cat(exclude)
        v = r.choice(k["values"])
        return {"where": [f"{x['alias']}.{k['col']} = '{v}'"],
                "en": r.choice([f" for {k['en']} {v}", f" for {v} {x['en_pl']}", f" where the {k['en']} is {v}", f" from {v} {x['en_pl']}"]),
                "fr": r.choice([f" pour {k['fr']} {v}", f" pour les {x['fr_pl']} {v}", f" quand {k['fr']} est {v}"]),
                "needs": {x["stem"]}, "cols": {k["col"]}}

    def filters(self, metric, exclude=(), time=0.8, other=0.35) -> dict:
        parts = []
        if self.r.random() < other:
            parts.append(self.other_filter(exclude, metric))
        if self.r.random() < time:
            parts.append(self.time_filter(("year",) * 6 + ("quarter", "month", "since", "range")))
        out = {"where": [], "en": "", "fr": "", "needs": set(), "cols": set()}
        for p in parts:
            for key in ("where", "en", "fr"):
                out[key] += p[key]
            out["needs"] |= p["needs"]
            out["cols"] |= p["cols"]
        return out

    def period(self, kinds=("month", "month", "month", "quarter", "year", "weekday")) -> dict:
        """A calendar grouping. shown: select expression, group: what GROUP BY and ORDER BY use."""
        w, kind = self.w, self.r.choice(kinds)
        if kind == "weekday" and not w.star:
            raise Skip
        expr = w.part(kind)
        en, fr = {"month": ("month", "le mois"), "quarter": ("quarter", "le trimestre"), "year": ("year", "l'année"),
                  "weekday": ("day of the week", "le jour de la semaine")}[kind]
        return {"kind": kind, "shown": expr if w.star else f"{expr} AS {kind}", "group": expr if w.star else kind,
                "name": w.cols[kind] if w.star else kind, "en": en, "fr": fr}

    # ------------------------------------------------------------ question shapes
    def total(self):
        mt, o = self.metric(), self.dom
        f = self.filters(mt, time=0.9, other=0.5)
        sql = f"SELECT {mt['expr']} AS {mt['alias']} {self.w.source(f['needs'])}{clause(f)}"
        M, N, E, F = mt["en"], mt["fr"], f["en"], f["fr"]
        art = quel(N)
        en = [f"What was the {M}{E}?", f"What is the {M}{E}?", f"Give me the {M}{E}.", f"{M}{E}"]
        fr = [f"{art} était {N}{F} ?", f"{art} est {N}{F} ?", f"Donne-moi {N}{F}.", f"{bare(N)}{F}"]
        if mt["kind"] == "count":
            P, Q = o["en_pl"], d_(o["fr_pl"])
            en = [f"How many {P} were there{E}?", f"How many {P}{E}?", f"Count the {P}{E}.", f"How many {P} were recorded{E}?"]
            fr = [f"Combien {Q} y a-t-il eu{F} ?", f"Combien {Q}{F} ?", f"Compte les {o['fr_pl']}{F}."]
        elif mt["kind"] == "distinct":
            x, one = mt["dim"], "une" if o["gender"] == "f" else "un"
            en += [f"How many different {x['en_pl']} had at least one {o['en']}{E}?", f"How many distinct {x['en_pl']} were active{E}?"]
            fr += [f"Combien {d_(x['fr_pl'])} ont eu au moins {one} {o['fr']}{F} ?"]
        elif mt["kind"] == "sum":
            en.append(f"Calculate the {M}{E}.")
            fr.append(f"Calcule {N}{F}.")
        return en, fr, sql, {}

    def weekend_split(self):
        mt, w, r = self.metric(("sum", "sum", "count", "avg")), self.w, self.r
        f = self.filters(mt, time=0.92, other=0.15)
        if w.is_weekend() in f["where"]:
            raise Skip
        test = w.is_weekend()
        sql = (f"SELECT CASE WHEN {test} THEN 'Weekend' ELSE 'Weekday' END AS day_type, {mt['expr']} AS {mt['alias']} "
               f"{w.source(f['needs'] | {'date'})}{clause(f)} GROUP BY day_type ORDER BY day_type ASC")
        M, N, E, F = mt["en"], mt["fr"], f["en"], f["fr"]
        en = [f"What was the {M} on weekends versus weekdays{E}?", f"Show the {M} for weekends against weekdays{E}.", f"Weekend vs weekday {M}{E}"]
        fr = [f"Montre {N} le week-end par rapport à la semaine{F}.", f"Donne {N} du week-end et celui des jours ouvrés{F}."]
        return en, fr, sql, {}

    def by_group(self):
        mt, w, r, o = self.metric(), self.w, self.r, self.dom
        tail_en = tail_fr = ""
        meta = {}
        if r.random() < 0.45:
            p = self.period()
            f = self.filters(mt, time=0.0 if p["kind"] == "year" else 0.92, other=0.3)
            needs, group, select = f["needs"] | {"date"}, p["group"], p["shown"]
            name_en, name_fr = p["en"], p["fr"]
            order = f" ORDER BY {group} ASC"
            if p["kind"] == "weekday":
                order = f" ORDER BY {mt['alias']} DESC"
            else:
                meta = {"ordered": True}
                tail_en, tail_fr = r.choice([("", ""), ("", ""), (", in date order", ", dans l'ordre chronologique")])
        else:
            x, k = self.cat()
            f = self.filters(mt, exclude=(k["col"],))
            needs, group = f["needs"] | {x["stem"]}, f"{x['alias']}.{k['col']}"
            select, name_en, name_fr = group, k["en"], k["fr"]
            order = f" ORDER BY {mt['alias']} DESC"
            if r.random() < 0.2:
                tail_en, tail_fr, meta = ", highest first", ", du plus grand au plus petit", {"ordered": True}
            elif r.random() < 0.15 and x["en"] not in name_en:
                name_en = f"{x['en']} {name_en}"
        sql = f"SELECT {select}, {mt['expr']} AS {mt['alias']} {w.source(needs)}{clause(f)} GROUP BY {group}{order}"
        E, F, b, M, N = f["en"] + tail_en, f["fr"] + tail_fr, bare(name_fr), mt["en"], mt["fr"]
        art = quel(N)
        en = [f"What was the {M} for each {name_en}{E}?", f"Show the {M} by {name_en}{E}.", f"Show the {M} per {name_en}{E}.",
              f"For each {name_en}, what was the {M}{E}?", f"Break down the {M} by {name_en}{E}.", f"{M} by {name_en}{E}"]
        fr = [f"{art} était {N} pour chaque {b}{F} ?", f"Montre {N} par {b}{F}.", f"Donne {N} pour chaque {b}{F}.",
              f"Pour chaque {b}, {art.lower()} était {N}{F} ?", f"Répartis {N} par {b}{F}.", f"{bare(N)} par {b}{F}"]
        if mt["short_en"]:
            en += [f"Show {mt['short_en']} by {name_en}{E}.", f"{mt['short_en']} per {name_en}{E}"]
            fr += [f"Montre {mt['short_fr']} par {b}{F}.", f"{bare(mt['short_fr'])} par {b}{F}"]
        if mt["kind"] == "count":
            en += [f"How many {o['en_pl']} were there for each {name_en}{E}?", f"How many {o['en_pl']} per {name_en}{E}?"]
            fr += [f"Combien {d_(o['fr_pl'])} y a-t-il eu par {b}{F} ?", f"Combien {d_(o['fr_pl'])} pour chaque {b}{F} ?"]
        if mt["kind"] == "distinct":
            y = mt["dim"]
            en += [f"How many distinct {y['en_pl']} had {o['en_pl']} for each {name_en}{E}?"] * 2
            fr += [f"Combien {d_(y['fr_pl'])} ont eu des {o['fr_pl']} pour chaque {b}{F} ?"] * 2
        return en, fr, sql, meta

    def two_groups(self):
        mt, w = self.metric(("sum", "count", "avg")), self.w
        x, k = self.cat()
        g1 = f"{x['alias']}.{k['col']}"
        if self.r.random() < 0.5:
            x2, k2 = self.cat(exclude=(k["col"],))
            f = self.time_filter() if self.r.random() < 0.9 else EMPTY
            shown = g2 = f"{x2['alias']}.{k2['col']}"
            needs, n2, b2 = {x["stem"], x2["stem"]}, k2["en"], bare(k2["fr"])
        else:
            p = self.period(("year", "quarter"))
            f = self.time_filter(("year",)) if p["kind"] == "quarter" else EMPTY
            shown, g2, needs, n2, b2 = p["shown"], p["group"], {x["stem"], "date"}, p["en"], bare(p["fr"])
        sql = (f"SELECT {g1}, {shown}, {mt['expr']} AS {mt['alias']} {w.source(needs | f['needs'])}{clause(f)} "
               f"GROUP BY {g1}, {g2} ORDER BY {g1} ASC, {g2} ASC")
        M, N, E, F, b = mt["en"], mt["fr"], f["en"], f["fr"], bare(k["fr"])
        en = [f"Show the {M} by {k['en']} and {n2}{E}.", f"What was the {M} for each {k['en']} and each {n2}{E}?"]
        fr = [f"Montre {N} par {b} et par {b2}{F}.", f"Donne {N} pour chaque {b} et chaque {b2}{F}."]
        return en, fr, sql, {}

    def superlative(self, mt, low):
        if feminine(mt["fr"]):
            return ("lowest", "la plus basse") if low else ("highest", "la plus élevée")
        return ("lowest", "le plus bas") if low else ("highest", "le plus élevé")

    def ranking(self):
        mt, w, r = self.metric(("sum", "sum", "sum", "count", "count", "avg", "distinct")), self.w, self.r
        k, low = r.choice((2, 3, 3, 5, 5, 5, 10, 4, 7)), r.random() < 0.18
        extra = extra_en = extra_fr = ""
        if r.random() < 0.68:
            x = r.choice(w.dims)
            if mt["kind"] == "distinct" and mt["dim"] is x:
                raise Skip
            select = f"{x['alias']}.{x['label']}"
            group = f"{x['alias']}.{x['key']}, {select}"
            f = self.filters(mt, exclude=(x["stem"],))
            en_pl, fr_pl, fem = x["en_pl"], x["fr_pl"], feminine(x["fr"])
            if r.random() < 0.22:
                c2 = r.choice(x["cats"])
                if c2["col"] in f["cols"]:
                    raise Skip
                extra = f", {x['alias']}.{c2['col']}"
                group += extra
                extra_en = r.choice([f" Include their {c2['en']}.", f" Also show the {c2['en']}."])
                extra_fr = r.choice([f" Indique aussi {c2['fr']}.", f" Ajoute {c2['fr']}."])
        else:
            x, c1 = self.cat()
            k = r.choice((2, 3))
            if len(c1["values"]) <= k:
                raise Skip
            select = group = f"{x['alias']}.{c1['col']}"
            f = self.filters(mt, exclude=(c1["col"],))
            en_pl, fr_pl, fem = c1["en_pl"], plural_fr(c1["fr"]), feminine(c1["fr"])
        sql = (f"SELECT {select}{extra}, {mt['expr']} AS {mt['alias']} {w.source(f['needs'] | {x['stem']})}{clause(f)} "
               f"GROUP BY {group} ORDER BY {mt['alias']} {'ASC' if low else 'DESC'} LIMIT {k}")
        K, KF = r.choice([str(k), NUM_EN[k]]), r.choice([str(k), NUM_FR[k]])
        hi_en, hi_fr = self.superlative(mt, low)
        Q, M, N, E, F = "Quelles" if fem else "Quels", mt["en"], mt["fr"], f["en"], f["fr"]
        side = "bottom" if low else "top"
        en = [f"Which {K} {en_pl} had the {hi_en} {M}{E}?", f"List the {K} {en_pl} with the {hi_en} {M}{E}.",
              f"{side} {k} {en_pl} by {M}{E}", f"Show the {side} {K} {en_pl} by {M}{E}, with the value."]
        fr = [f"{Q} sont les {KF} {fr_pl} avec {N} {hi_fr}{F} ?", f"Liste les {KF} {fr_pl} ayant {N} {hi_fr}{F}.",
              f"Les {KF} {fr_pl} avec {N} {hi_fr}{F}" if low else f"Top {k} {fr_pl} selon {N}{F}"]
        if mt["short_en"] and not low:
            en += [f"Which {K} {en_pl} had the most {mt['short_en']}{E}?", f"What are the top {K} {en_pl} for {mt['short_en']}{E}?"]
            fr += [f"{Q} sont les {KF} {fr_pl} avec le plus {d_(bare(mt['short_fr']))}{F} ?"]
        if extra:
            en = [q + ("" if q[-1] in ".?" else ".") + extra_en for q in en]
            fr = [q + ("" if q[-1] in ".?" else ".") + extra_fr for q in fr]
        return en, fr, sql, {"ordered": True, "tie": k}

    def best_one(self):
        mt, w, r = self.metric(("sum", "sum", "count", "avg", "distinct")), self.w, self.r
        low, pick = r.random() < 0.2, r.random()
        if pick < 0.4:
            p = self.period(("month", "month", "quarter", "weekday"))
            f = self.filters(mt, time=1.0, other=0.2)
            select, group, needs, en1, noun = p["shown"], p["group"], {"date"}, p["en"], p["fr"]
        elif pick < 0.75:
            x, k = self.cat()
            f = self.filters(mt, exclude=(k["col"],))
            select = group = f"{x['alias']}.{k['col']}"
            needs, en1, noun = {x["stem"]}, k["en"], k["fr"]
        else:
            x = r.choice(w.dims)
            if mt["kind"] == "distinct" and mt["dim"] is x:
                raise Skip
            f = self.filters(mt, exclude=(x["stem"],))
            select = f"{x['alias']}.{x['label']}"
            group, needs, en1, noun = f"{x['alias']}.{x['key']}, {select}", {x["stem"]}, x["en"], x["fr"]
        sql = (f"SELECT {select}, {mt['expr']} AS {mt['alias']} {w.source(f['needs'] | needs)}{clause(f)} GROUP BY {group} "
               f"ORDER BY {mt['alias']} {'ASC' if low else 'DESC'} LIMIT 1")
        hi_en, hi_fr = self.superlative(mt, low)
        M, N, E, F, one = mt["en"], mt["fr"], f["en"], f["fr"], bare(noun)
        en = [f"Which {en1} had the {hi_en} {M}{E}?", f"What was the {'worst' if low else 'best'} {en1} by {M}{E}?",
              f"Which {en1} had the {hi_en} {M}{E}, and how much was it?", f"Find the {en1} with the {hi_en} {M}{E}."]
        fr = [f"{quel(noun)} {one} a eu {N} {hi_fr}{F} ?", f"{quel(noun)} {one} a {N} {hi_fr}{F}, et combien ?", f"Trouve {noun} avec {N} {hi_fr}{F}."]
        return en, fr, sql, {"tie": 1}

    def share(self):
        w, r = self.w, self.r
        if r.random() < 0.6:
            mt = self.metric(("sum", "sum", "count"))
            x, k = self.cat()
            v, needs = r.choice(k["values"]), {x["stem"]}
            test = f"{x['alias']}.{k['col']} = '{v}'"
            en_w = r.choice([f"came from {v} {x['en_pl']}", f"came from {k['en']} {v}", f"is linked to {k['en']} {v}"])
            fr_w = r.choice([f"vient des {x['fr_pl']} {v}", f"correspond {to(k['fr'])} {v}", f"concerne {k['fr']} {v}"])
        else:
            mt = self.metric(("count",))
            if r.random() < 0.3:
                test, needs, en_w, fr_w = w.is_weekend(), {"date"}, "happened on a weekend", "a eu lieu le week-end"
            else:
                test, en_w, fr_w = self.threshold()
                needs, en_w = set(), "had" + en_w.removeprefix("with")
                fr_w = "correspond à des cas " + fr_w
        f = self.time_filter(("year",) * 5 + ("quarter",)) if r.random() < 0.92 else EMPTY
        top, bottom = ((f"SUM(CASE WHEN {test} THEN 1 ELSE 0 END)", "COUNT(*)") if mt["kind"] == "count"
                       else (f"SUM(CASE WHEN {test} THEN {mt['col']} ELSE 0 END)", mt["raw"]))
        sql = f"SELECT ROUND(100.0 * {top} / {bottom}, 2) AS percentage {w.source(f['needs'] | needs)}{clause(f)}"
        S, T, E, F = mt["short_en"], de(mt["short_fr"]), f["en"], f["fr"]
        en = [f"What percentage of {S}{E} {en_w}?", f"What share of {S}{E} {en_w}, in percent?", f"Percentage of {S} that {en_w}{E}"]
        fr = [f"Quel pourcentage {T}{F} {fr_w} ?", f"Quelle part {T}{F} {fr_w}, en pourcentage ?", f"Quelle proportion {T} {fr_w}{F} (en %) ?"]
        return en, fr, sql, {}

    def share_by_group(self):
        mt, w = self.metric(("sum", "count")), self.w
        x, k = self.cat()
        f, g, b = self.time_filter(("year",)), f"{x['alias']}.{k['col']}", bare(k["fr"])
        sql = (f"SELECT {g}, ROUND(100.0 * {mt['raw']} / SUM({mt['raw']}) OVER (), 2) AS percentage {w.source(f['needs'] | {x['stem']})}"
               f"{clause(f)} GROUP BY {g} ORDER BY percentage DESC")
        S, T = mt["short_en"], de(mt["short_fr"])
        en = [f"What percentage of {S} does each {k['en']} represent{f['en']}?", f"Show the share of {S} by {k['en']}{f['en']}, in percent."]
        fr = [f"Quel pourcentage {T} représente chaque {b}{f['fr']} ?", f"Montre la part {T} par {b}{f['fr']}, en pourcentage."]
        return en, fr, sql, {}

    def year_columns(self):
        mt, w, r = self.metric(("sum", "sum", "count")), self.w, self.r
        x, k = self.cat()
        a, b = sorted(r.sample(YEARS, 2))
        g, value = f"{x['alias']}.{k['col']}", "1" if mt["kind"] == "count" else mt["col"]
        ea, eb = (f"SUM(CASE WHEN {w.part('year')} = {y} THEN {value} ELSE 0 END)" for y in (a, b))
        src, M, N, B, K = w.source({x["stem"], "date"}), mt["en"], mt["fr"], bare(k["fr"]), k["en"]
        if r.random() < 0.7:
            if mt["expr"].startswith("ROUND"):
                ea, eb = f"ROUND({ea}, 2)", f"ROUND({eb}, 2)"
            sql = f"SELECT {g}, {ea} AS total_{a}, {eb} AS total_{b} {src} GROUP BY {g} ORDER BY {g} ASC"
            en = [f"Compare the {M} in {a} and {b} for each {K}, with one column per year.", f"For every {K}, put the {M} of {a} and {b} side by side.",
                  f"Show {a} and {b} {M} by {K} in separate columns."]
            fr = [f"Compare {N} en {a} et {b} pour chaque {B}, avec une colonne par année.", f"Pour chaque {B}, mets côte à côte {N} de {a} et de {b}.",
                  f"Montre {N} de {a} et {b} par {B}, dans des colonnes séparées."]
        else:
            sql = f"SELECT {g}, ROUND(100.0 * ({eb} - {ea}) / {ea}, 2) AS growth_percent {src} GROUP BY {g} ORDER BY growth_percent DESC"
            en = [f"By what percentage did the {M} change between {a} and {b} for each {K}?", f"Growth in % of {mt['short_en']} from {a} to {b} by {K}"]
            fr = [f"De quel pourcentage {N} a-t-il changé entre {a} et {b} pour chaque {B} ?", f"Évolution en % {de(mt['short_fr'])} de {a} à {b} par {B}"]
        return en, fr, sql, {}

    def best_per_group(self):
        mt, w, r = self.metric(("sum", "sum", "count")), self.w, self.r
        x, k = self.cat()
        pick = r.random()
        if pick < 0.5:
            x2, k2 = self.cat(exclude=(k["col"],))
            shown = g2 = f"{x2['alias']}.{k2['col']}"
            name, needs, en2, noun = k2["col"], {x2["stem"]}, k2["en"], k2["fr"]
        elif pick < 0.85:
            x2 = r.choice(w.dims)
            shown = f"{x2['alias']}.{x2['label']}"
            g2, name, needs, en2, noun = f"{x2['alias']}.{x2['key']}, {shown}", x2["label"], {x2["stem"]}, x2["en"], x2["fr"]
        else:
            p = self.period(("month",))
            shown, g2, name, needs, en2, noun = p["shown"], p["group"], p["name"], {"date"}, p["en"], p["fr"]
        if name == k["col"]:
            raise Skip
        f = self.filters(mt, time=0.9, other=0.0)
        g, c1 = f"{x['alias']}.{k['col']}", k["col"]
        out = "ROUND(total, 2)" if mt["expr"].startswith("ROUND") else "total"
        sql = (f"WITH totals AS (SELECT {g}, {shown}, {mt['raw']} AS total {w.source(f['needs'] | needs | {x['stem']})}{clause(f)} GROUP BY {g}, {g2}), "
               f"ranked AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY {c1} ORDER BY total DESC) AS rn FROM totals) "
               f"SELECT {c1}, {name}, {out} AS {mt['alias']} FROM ranked WHERE rn = 1 ORDER BY {c1} ASC")
        M, N, E, F, B, K = mt["en"], mt["fr"], f["en"], f["fr"], bare(k["fr"]), k["en"]
        en = [f"For each {K}, which {en2} had the highest {M}{E}?", f"What is the top {en2} by {M} in each {K}{E}?", f"Give the best {en2} per {K} according to {M}{E}."]
        fr = [f"Pour chaque {B}, {quel(noun).lower()} {bare(noun)} a {N} le plus élevé{F} ?", f"Donne, par {B}, {noun} avec {N} le plus élevé{F}."]
        return en, fr, sql, {"group_tie": True}

    def running(self):
        mt, w = self.metric(("sum", "sum", "count")), self.w
        f, t, p = self.filters(mt, time=0.0, other=0.25), self.time_filter(("year",)), self.period(("month",))
        name, real = p["name"], mt["expr"].startswith("ROUND")
        one, run = "total", f"SUM(total) OVER (ORDER BY {name})"
        if real:
            one, run = f"ROUND({one}, 2)", f"ROUND({run}, 2)"
        sql = (f"WITH monthly AS (SELECT {p['shown']}, {mt['raw']} AS total {w.source(f['needs'] | {'date'})} WHERE {' AND '.join(f['where'] + t['where'])} "
               f"GROUP BY {p['group']}) SELECT {name}, {one} AS {mt['alias']}, {run} AS running_total FROM monthly ORDER BY {name} ASC")
        M, N, E, F = mt["en"], mt["fr"], f["en"] + t["en"], f["fr"] + t["fr"]
        en = [f"Show the {M} per month with a cumulative total{E}.", f"How did the {M} build up month after month{E}? Show monthly and cumulative values.",
              f"Monthly {mt['short_en']} and year-to-date total{E}"]
        fr = [f"Montre {N} par mois avec le total cumulé{F}.", f"Donne {N} de chaque mois et le cumul depuis janvier{F}.", f"{bare(mt['short_fr'])} par mois et cumul{F}"]
        return en, fr, sql, {"ordered": True}

    def inactive(self):
        w, r, o = self.w, self.r, self.dom
        x = r.choice(w.dims)
        f = self.time_filter(("year", "year", "year", "quarter", "since"))
        sub = f"(SELECT {w.fa}.{x['fk']} {w.source({'date'})}{clause(f)})"
        E, F, P, Q, fact = f["en"], f["fr"], x["en_pl"], x["fr_pl"], o["fr"]
        none = "aucune" if o["gender"] == "f" else "aucun"
        if r.random() < 0.65:
            sql = f"SELECT COUNT(*) AS {x['stem']}_count FROM {x['table']} WHERE {x['key']} NOT IN {sub}"
            en = [f"How many {P} had no {o['en_pl']}{E}?", f"How many {P} did not have a single {o['en']}{E}?", f"Count the {P} without any {o['en']}{E}."]
            fr = [f"Combien {d_(Q)} n'ont eu {none} {fact}{F} ?", f"Compte les {Q} sans {none} {fact}{F}."]
        else:
            sql = f"SELECT {x['label']} FROM {x['table']} WHERE {x['key']} NOT IN {sub} ORDER BY {x['label']} ASC"
            en = [f"Which {P} had no {o['en_pl']}{E}?", f"List the {P} without any {o['en']}{E}."]
            fr = [f"{quel(x['fr'], True)} {Q} n'ont eu {none} {fact}{F} ?", f"Liste les {Q} sans {none} {fact}{F}."]
        return en, fr, sql, {}

    def having(self):
        w, r, o = self.w, self.r, self.dom
        x = r.choice(w.dims)
        f = self.time_filter(("year", "year", "year", "quarter"))
        E, F, P, Q, needs = f["en"], f["fr"], x["en_pl"], x["fr_pl"], {"date"}
        if r.random() < 0.5:
            other = next(y for y in w.dims if y is not x)
            k = r.choice(other["cats"])
            v = r.randint(2, len(k["values"]))
            needs |= {other["stem"]}
            test = f"COUNT(DISTINCT {other['alias']}.{k['col']}) >= {v}"
            V, VF = r.choice([str(v), NUM_EN[v]]), r.choice([str(v), NUM_FR[v]])
            many = "différentes" if feminine(k["fr"]) else "différents"
            en_w, fr_w = f"{o['en_pl']} in at least {V} different {k['en_pl']}", f"des {o['fr_pl']} dans au moins {VF} {plural_fr(k['fr'])} {many}"
        else:
            v, least = r.choice((2, 3, 4, 5, 8, 10)), r.random() < 0.5
            test = f"COUNT(*) {'>=' if least else '>'} {v}"
            en_w, fr_w = f"{'at least' if least else 'more than'} {v} {o['en_pl']}", f"{'au moins' if least else 'plus de'} {v} {o['fr_pl']}"
        if r.random() < 0.65:
            sql = (f"SELECT COUNT(*) AS {x['stem']}_count FROM (SELECT {w.fa}.{x['fk']} {w.source(needs)}{clause(f)} "
                   f"GROUP BY {w.fa}.{x['fk']} HAVING {test})")
            en = [f"How many {P} had {en_w}{E}?", f"Count the {P} with {en_w}{E}."]
            fr = [f"Combien {d_(Q)} ont eu {fr_w}{F} ?", f"Compte les {Q} avec {fr_w}{F}."]
        else:
            label = f"{x['alias']}.{x['label']}"
            sql = (f"SELECT {label} {w.source(needs | {x['stem']})}{clause(f)} GROUP BY {x['alias']}.{x['key']}, {label} "
                   f"HAVING {test} ORDER BY {label} ASC")
            en = [f"Which {P} had {en_w}{E}?", f"List the {P} with {en_w}{E}."]
            fr = [f"{quel(x['fr'], True)} {Q} ont eu {fr_w}{F} ?", f"Liste les {Q} avec {fr_w}{F}."]
        return en, fr, sql, {}

    def about_dimension(self):
        """Questions one dimension table answers alone: no join belongs in the query."""
        r, x = self.r, self.r.choice(self.w.dims)
        t, P, Q, num, k = x["table"], x["en_pl"], x["fr_pl"], x["num"], r.choice(x["cats"])
        K, B, col, total = k["en"], bare(k["fr"]), k["col"], f"{x['stem']}_count"
        count = f"COUNT(*) AS {total}"
        kind = r.choice(["per_cat", "per_cat", "one_cat", "all", "values", "top_cat", "top_pair"]
                        + (["num_top", "num_top", "num_agg", "num_agg", "num_one", "num_over", "above_avg"] if num else []))
        if kind == "per_cat":
            return ([f"How many {P} are there in each {K}?", f"Count the {P} by {K}.", f"Number of {P} per {K}", f"How are the {P} distributed by {K}?"],
                    [f"Combien {d_(Q)} y a-t-il par {B} ?", f"Compte les {Q} par {B}.", f"Nombre {d_(Q)} pour chaque {B}"],
                    f"SELECT {col}, {count} FROM {t} GROUP BY {col} ORDER BY {total} DESC", {})
        if kind == "one_cat":
            v = r.choice(k["values"])
            return ([f"How many {P} have the {K} {v}?", f"How many {v} {P} are there?", f"Count the {P} where the {K} is {v}."],
                    [f"Combien {d_(Q)} ont {k['fr']} {v} ?", f"Compte les {Q} dont {k['fr']} est {v}."], f"SELECT {count} FROM {t} WHERE {col} = '{v}'", {})
        if kind == "all":
            return ([f"How many {P} are there?", f"How many {P} do we have in total?"],
                    [f"Combien {d_(Q)} y a-t-il ?", f"Combien {d_(Q)} avons-nous au total ?"], f"SELECT {count} FROM {t}", {})
        if kind == "values":
            return ([f"Which {k['en_pl']} exist for the {P}?", f"List the different {k['en_pl']} of the {P}."],
                    [f"Liste les valeurs possibles pour {k['fr']} des {Q}.", f"Quelles valeurs existent pour {k['fr']} des {Q} ?"],
                    f"SELECT DISTINCT {col} FROM {t} ORDER BY {col} ASC", {})
        if kind == "top_cat":
            return ([f"Which {K} has the most {P}?", f"What is the most common {K} among the {P}?"], [f"{quel(k['fr'])} {B} a le plus {d_(Q)} ?"],
                    f"SELECT {col}, {count} FROM {t} GROUP BY {col} ORDER BY {total} DESC LIMIT 1", {"tie": 1})
        if kind == "top_pair":
            if len(x["cats"]) < 2:
                raise Skip
            k2 = next(y for y in x["cats"] if y is not k)
            sql = (f"WITH counts AS (SELECT {col}, {k2['col']}, COUNT(*) AS n FROM {t} GROUP BY {col}, {k2['col']}), "
                   f"ranked AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY {col} ORDER BY n DESC) AS rn FROM counts) "
                   f"SELECT {col}, {k2['col']}, n AS {total} FROM ranked WHERE rn = 1 ORDER BY {col} ASC")
            return ([f"In each {K}, which {k2['en']} is the most common among {P}?", f"For every {K}, give the {k2['en']} with the largest number of {P}."],
                    [f"Pour chaque {B}, {quel(k2['fr']).lower()} {bare(k2['fr'])} est le plus fréquent parmi les {Q} ?", f"Donne, par {B}, {k2['fr']} qui a le plus {d_(Q)}."],
                    sql, {"group_tie": True})
        N, Z, label, nc = num["en"], num["fr"], x["label"], num["col"]
        if kind == "num_top":
            j, low = r.choice((1, 3, 5, 10, 4)), r.random() < 0.25
            if x["size"] <= j:
                raise Skip
            hi_en = "lowest" if low else "highest"
            hi_fr = ("la plus faible" if low else "la plus élevée") if feminine(Z) else ("le plus faible" if low else "le plus élevé")
            sql = f"SELECT {label}, {nc} FROM {t} ORDER BY {nc} {'ASC' if low else 'DESC'} LIMIT {j}"
            if j == 1:
                return ([f"Which {x['en']} has the {hi_en} {N}?", f"What is the {x['en']} with the {hi_en} {N}?"], [f"{quel(x['fr'])} {bare(x['fr'])} a {Z} {hi_fr} ?"], sql, {"tie": 1})
            J, JF = r.choice([str(j), NUM_EN[j]]), r.choice([str(j), NUM_FR[j]])
            return ([f"Which {J} {P} have the {hi_en} {N}?", f"Show the {J} {P} with the {hi_en} {N}, and that value.", f"The {J} {P} with the {hi_en} {N}"],
                    [f"{quel(x['fr'], True)} sont les {JF} {Q} avec {Z} {hi_fr} ?", f"Montre les {JF} {Q} ayant {Z} {hi_fr}, avec la valeur."], sql, {"ordered": True, "tie": j})
        fn, fe, ff = r.choice([("AVG", "average", "la moyenne"), ("AVG", "average", "la moyenne"), ("MAX", "highest", "le maximum"), ("MIN", "lowest", "le minimum")])
        value = f"ROUND(AVG({nc}), 2)" if fn == "AVG" else f"{fn}({nc})"
        if kind == "num_agg":
            return ([f"What is the {fe} {N} of the {P} by {K}?", f"Show the {fe} {N} for each {x['en']} {K}.", f"{fe} {N} of {P} per {K}"],
                    [f"{quel(ff)} est {ff} {de(Z)} des {Q} par {B} ?", f"Montre {ff} {de(Z)} des {Q} pour chaque {B}."],
                    f"SELECT {col}, {value} AS {fe}_{nc} FROM {t} GROUP BY {col} ORDER BY {fe}_{nc} DESC", {})
        if kind == "num_one":
            return ([f"What is the {fe} {N} of the {P}?", f"Give the {fe} {N} across all {P}."], [f"{quel(ff)} est {ff} {de(Z)} des {Q} ?"],
                    f"SELECT {value} AS {fe}_{nc} FROM {t}", {})
        if kind == "num_over":
            v = int(num["lo"] + (num["hi"] - num["lo"]) * r.choice([.2, .4, .5, .6, .8]))
            return ([f"How many {P} have a {N} above {v}?", f"Count the {P} whose {N} is greater than {v}."],
                    [f"Combien {d_(Q)} ont {Z} au-dessus de {v} ?", f"Compte les {Q} dont {Z} dépasse {v}."], f"SELECT {count} FROM {t} WHERE {nc} > {v}", {})
        return ([f"How many {P} have a {N} above the average?", f"Count the {P} with an above-average {N}."],
                [f"Combien {d_(Q)} ont {Z} au-dessus de la moyenne ?"], f"SELECT {count} FROM {t} WHERE {nc} > (SELECT AVG({nc}) FROM {t})", {})

    def since(self):
        """Counting by a text date stored in a dimension: needs strftime, not the date table."""
        r, options = self.r, [x for x in self.w.dims if x["since"]]
        if not options:
            raise Skip
        x = r.choice(options)
        (col, verb, verb_fr), t, P, Q, y = x["since"], x["table"], x["en_pl"], d_(x["fr_pl"]), r.choice((2022, 2023, 2024, 2025))
        total, test = f"{x['stem']}_count", f"strftime('%Y', {col}) = '{y}'"
        kind = r.choice(["month", "month", "month", "year", "one", "newest", "cat"])
        if kind == "month":
            return ([f"How many {P} {verb} per month in {y}?", f"Show how many {P} {verb} month by month during {y}.", f"Monthly count of {P} that {verb} during {y}"],
                    [f"Combien {Q} {verb_fr} par mois en {y} ?", f"Montre, mois par mois, combien {Q} {verb_fr} en {y}."],
                    f"SELECT CAST(strftime('%m', {col}) AS INTEGER) AS month, COUNT(*) AS {total} FROM {t} WHERE {test} GROUP BY month ORDER BY month ASC", {"ordered": True})
        if kind == "year":
            return ([f"How many {P} {verb} each year?", f"Number of {P} that {verb}, by year"], [f"Combien {Q} {verb_fr} chaque année ?"],
                    f"SELECT CAST(strftime('%Y', {col}) AS INTEGER) AS year, COUNT(*) AS {total} FROM {t} GROUP BY year ORDER BY year ASC", {"ordered": True})
        if kind == "one":
            return ([f"How many {P} {verb} in {y}?", f"Count the {P} that {verb} during {y}."], [f"Combien {Q} {verb_fr} en {y} ?"],
                    f"SELECT COUNT(*) AS {total} FROM {t} WHERE {test}", {})
        if kind == "cat":
            k = r.choice(x["cats"])
            return ([f"How many {P} {verb} in {y}, by {k['en']}?", f"For each {k['en']}, how many {P} {verb} in {y}?"], [f"Combien {Q} {verb_fr} en {y}, par {bare(k['fr'])} ?"],
                    f"SELECT {k['col']}, COUNT(*) AS {total} FROM {t} WHERE {test} GROUP BY {k['col']} ORDER BY {total} DESC", {})
        j = r.choice((3, 5))
        return ([f"Which {j} {P} {verb} most recently?", f"List the {j} {P} that {verb} last, with the date."], [f"Liste les {j} {x['fr_pl']} qui {verb_fr} le plus récemment, avec la date."],
                f"SELECT {x['label']}, {col} FROM {t} ORDER BY {col} DESC LIMIT {j}", {"ordered": True, "tie": j})

    SHAPES = {"total": 15, "by_group": 23, "weekend_split": 3, "two_groups": 4, "ranking": 15, "best_one": 8, "share": 7, "share_by_group": 2,
              "year_columns": 5, "best_per_group": 6, "running": 4, "inactive": 4, "having": 5, "about_dimension": 14, "since": 6}

    def compose(self):
        shape = self.r.choices(list(self.SHAPES), list(self.SHAPES.values()))[0]
        return (shape, *getattr(self, shape)())


# ---------------------------------------------------------------- build
def tidy(text: str, r: random.Random) -> str:
    """Usually a clean sentence; sometimes typed quickly, as people do."""
    text = re.sub(r"\s+", " ", text).strip()
    style = r.random()
    if style < 0.82:
        return text[0].upper() + text[1:]
    text = text[0].lower() + text[1:].rstrip(".? ")
    if style > 0.94:
        text = "".join(ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn")
    return text


def ambiguous(db, sql: str, meta: dict) -> bool:
    """True when equal values sit at the cut-off: more than one answer would be right."""
    if meta.get("tie"):
        free = re.sub(r" LIMIT \d+$", "", sql)
        cursor = db.execute(free)
        column = [x[0] for x in cursor.description].index(re.search(r"ORDER BY (\w+) (?:ASC|DESC)$", free).group(1))
        values = [row[column] for row in cursor.fetchall()][: meta["tie"] + 1]
        return len(values) != len(set(values))
    if meta.get("group_tie"):
        return len(db.execute(sql.replace("ROW_NUMBER()", "RANK()")).fetchall()) != len(db.execute(sql).fetchall())
    return False


def generate(variants: int, per_variant: int, seed: int, dev: bool, db_dir: Path | None = None):
    rows, stats, asked = [], Counter(), set()
    for domain in DOMAINS:
        if (domain["name"] in DEV) != dev:
            continue
        for number in range(variants):
            name = f"{domain['name']}-{number:02d}"
            rng = random.Random(f"{seed}-{name}-{dev}")
            w = Warehouse(domain, rng)
            composer = Composer(w, rng)
            if db_dir:
                db_dir.mkdir(parents=True, exist_ok=True)
                (db_dir / f"{name}.db").unlink(missing_ok=True)
                copy = sqlite3.connect(db_dir / f"{name}.db")
                w.db.backup(copy)
                copy.close()
            made = tries = 0
            while made < per_variant and tries < per_variant * 40:
                tries += 1
                try:
                    shape, en, fr, sql, meta = composer.compose()
                except Skip:
                    stats["skipped"] += 1
                    continue
                language = rng.choice(("en", "fr"))
                question = tidy(rng.choice(en if language == "en" else fr), rng)
                if (name, question) in asked:
                    continue
                try:
                    result = w.db.execute(sql).fetchmany(101)
                except sqlite3.Error as error:  # a generator bug: stop instead of hiding it
                    raise RuntimeError(f"{name}/{shape}: {error}\n{sql}") from error
                if not result or len(result) > 100 or any(v is None for v in result[0]) or ambiguous(w.db, sql, meta):
                    stats["rejected"] += 1
                    continue
                asked.add((name, question))
                made += 1
                stats[f"shape:{shape}"] += 1
                stats[f"language:{language}"] += 1
                row = {"id": f"v3-{name}-{made:04d}", "shape": shape, "language": language, "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"Schema:\n{w.schema}\n\nQuestion: {question}"},
                    {"role": "assistant", "content": sql}]}
                if dev:
                    row.update(db=f"{name}.db", ordered=bool(meta.get("ordered")))
                rows.append(row)
    return rows, stats


def check_leaks(rows: list[dict]) -> None:
    def key(text):
        return re.sub(r"\W+", " ", text.lower()).strip()

    cases = json.loads((ROOT / "eval" / "warehouse_cases.json").read_text(encoding="utf-8"))
    holdout = {key(c[k]) for c in cases for k in ("question_en", "question_fr")}
    for row in rows:
        user = row["messages"][1]["content"]
        if re.search(r"fact_sales|dim_product|dim_customer", user + row["messages"][2]["content"]):
            raise RuntimeError(f"Warehouse table leaked into {row['id']}")
        if key(user.split("Question:")[-1]) in holdout:
            raise RuntimeError(f"Holdout question leaked into {row['id']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--variants", type=int, default=24, help="schema variants per training domain")
    parser.add_argument("--per-variant", type=int, default=26)
    parser.add_argument("--public", type=int, default=600, help="public single-table examples mixed into train")
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    train, stats = generate(args.variants, args.per_variant, args.seed, dev=False)
    dev, dev_stats = generate(5, 30, args.seed, dev=True, db_dir=args.out / "dev_db")
    public = ROOT / "training" / "processed" / "train.jsonl"
    if args.public and public.exists():
        rows = [json.loads(line) for line in public.read_text(encoding="utf-8").splitlines()]
        random.Random(args.seed).shuffle(rows)
        for row in rows[:args.public]:
            row["messages"][2]["content"] = row["messages"][2]["content"].strip().rstrip(";")
            train.append({"id": f"public-{row['id']}", "shape": "public", "language": "en", "messages": row["messages"]})
    check_leaks(train + dev)
    random.Random(args.seed).shuffle(train)
    for name, rows in (("train", train), ("dev", dev)):
        (args.out / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(f"{name}: {len(rows)} examples, {len({r['messages'][1]['content'].split('Question:')[0] for r in rows})} schemas")
    print("train", json.dumps(dict(sorted(stats.items()))))
    print("dev", json.dumps(dict(sorted(dev_stats.items()))))
    print("Leak check passed.")


if __name__ == "__main__":
    main()
