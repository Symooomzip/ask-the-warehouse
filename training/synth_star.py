"""Generate execution-verified English/French text-to-SQL examples on invented star schemas.

Why: the pilot adapter, trained on public data that is mostly single-table, did
not learn to join a fact table to its dimensions (4/80 on the warehouse holdout).

Leakage rules:
- No domain uses the sales warehouse's tables, columns, values or question text.
  The holdout therefore measures transfer to an unseen schema and wording.
- The analytic *question shapes* (ranking, monthly totals, shares, ...) are common
  BI patterns and do overlap with the holdout's. Documentation says so.
- Two whole domains are reserved for the dev split, so dev loss measures
  cross-schema transfer as well.

Every example's SQL is executed on a generated SQLite database for its domain
and kept only if it runs and returns between 1 and 100 rows.
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import json
from pathlib import Path
import random
import sqlite3

SYSTEM = (
    "Translate the user's question into one read-only SQLite SELECT query. "
    "Use only the listed tables and columns. Return SQL only, without markdown or explanation."
)
ROOT = Path(__file__).resolve().parents[1]
YEARS = (2023, 2024, 2025)
MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
             "septembre", "octobre", "novembre", "décembre"]
DEV_DOMAINS = {"gym", "courses"}

# ---------------------------------------------------------------- domains
# label: the entity a dimension describes (en plural, fr plural, fr gender m/f).
# cats: categorical columns with values. num: one numeric attribute. since: a date text column.
DOMAINS = [
    {"name": "library", "fact": "fact_loans", "fkey": "loan_id", "count": ("loans", "prêts", "m"),
     "measures": [("late_fee", "REAL", "late fees", "frais de retard", (0, 15)),
                  ("days_borrowed", "INTEGER", "days borrowed", "jours d'emprunt", (1, 30))],
     "date": ("dim_date", "date_id", "date"),
     "dims": [
         {"table": "dim_member", "key": "member_id", "n": 260, "label": ("name", "members", "membres", "m"),
          "cats": [("city", "city", "ville", ["Lyon", "Lille", "Nantes", "Bordeaux", "Nice", "Toulouse", "Rennes", "Dijon"]),
                   ("membership_type", "membership type", "type d'abonnement", ["Student", "Adult", "Senior", "Family"])],
          "since": ("join_date", "joined", "se sont inscrits")},
         {"table": "dim_book", "key": "book_id", "n": 140, "label": ("title", "books", "livres", "m"),
          "cats": [("genre", "genre", "genre", ["Fiction", "History", "Science", "Poetry", "Children", "Travel"])],
          "num": ("price", "REAL", "price", "prix", (5, 60))},
     ]},
    {"name": "airline", "fact": "fact_bookings", "fkey": "booking_id", "count": ("bookings", "réservations", "f"),
     "measures": [("fare", "REAL", "fares", "tarifs", (40, 900)),
                  ("seats", "INTEGER", "seats booked", "sièges réservés", (1, 5))],
     "date": ("dim_calendar", "calendar_id", "full_date"),
     "dims": [
         {"table": "dim_passenger", "key": "passenger_id", "n": 400, "label": ("name", "passengers", "passagers", "m"),
          "cats": [("country", "country", "pays", ["France", "Canada", "Belgium", "Spain", "Italy", "Japan", "Brazil"]),
                   ("loyalty_tier", "loyalty tier", "niveau de fidélité", ["Bronze", "Silver", "Gold", "Platinum"])],
          "since": ("signup_date", "signed up", "se sont inscrits")},
         {"table": "dim_flight", "key": "flight_id", "n": 60, "label": ("route", "routes", "lignes", "f"),
          "cats": [("aircraft", "aircraft type", "type d'avion", ["A320", "A350", "B737", "B787", "E190"]),
                   ("origin_city", "origin city", "ville de départ", ["Paris", "Montreal", "Madrid", "Rome", "Tokyo", "Lisbon"])],
          "num": ("distance_km", "INTEGER", "distance", "distance", (300, 9000))},
     ]},
    {"name": "clinic", "fact": "fact_visits", "fkey": "visit_id", "count": ("visits", "consultations", "f"),
     "measures": [("cost", "REAL", "visit costs", "coûts de consultation", (20, 400)),
                  ("duration_minutes", "INTEGER", "minutes of care", "minutes de soin", (10, 90))],
     "date": ("dim_day", "day_id", "day_date"),
     "dims": [
         {"table": "dim_patient", "key": "patient_id", "n": 500, "label": ("name", "patients", "patients", "m"),
          "cats": [("city", "city", "ville", ["Geneva", "Lausanne", "Bern", "Zurich", "Basel", "Lugano"]),
                   ("insurance_plan", "insurance plan", "assurance", ["Basic", "Standard", "Premium"])],
          "since": ("registered_on", "registered", "se sont enregistrés")},
         {"table": "dim_doctor", "key": "doctor_id", "n": 40, "label": ("name", "doctors", "médecins", "m"),
          "cats": [("specialty", "specialty", "spécialité", ["Cardiology", "Dermatology", "Pediatrics", "Neurology", "General"])],
          "num": ("hourly_rate", "REAL", "hourly rate", "tarif horaire", (60, 250))},
     ]},
    {"name": "streaming", "fact": "fact_streams", "fkey": "stream_id", "count": ("streams", "visionnages", "m"),
     "measures": [("minutes_watched", "INTEGER", "minutes watched", "minutes regardées", (3, 180)),
                  ("revenue", "REAL", "revenue", "revenus", (0.1, 4))],
     "date": ("dim_date", "date_key", "calendar_date"),
     "dims": [
         {"table": "dim_viewer", "key": "viewer_id", "n": 600, "label": ("username", "viewers", "spectateurs", "m"),
          "cats": [("country", "country", "pays", ["France", "Canada", "Senegal", "Belgium", "Switzerland", "Tunisia"]),
                   ("plan", "subscription plan", "formule", ["Free", "Basic", "Premium"])],
          "since": ("signup_date", "signed up", "se sont inscrits")},
         {"table": "dim_title", "key": "title_id", "n": 120, "label": ("title", "titles", "titres", "m"),
          "cats": [("genre", "genre", "genre", ["Drama", "Comedy", "Documentary", "Animation", "Thriller"])],
          "num": ("runtime_minutes", "INTEGER", "runtime", "durée", (20, 180))},
     ]},
    {"name": "logistics", "fact": "fact_shipments", "fkey": "shipment_id", "count": ("shipments", "expéditions", "f"),
     "measures": [("shipping_cost", "REAL", "shipping costs", "frais d'expédition", (5, 600)),
                  ("weight_kg", "REAL", "shipped weight", "poids expédié", (0.5, 900))],
     "date": ("dim_calendar", "cal_id", "cal_date"),
     "dims": [
         {"table": "dim_client", "key": "client_id", "n": 180, "label": ("company", "clients", "clients", "m"),
          "cats": [("industry", "industry", "secteur", ["Retail", "Pharma", "Automotive", "Food", "Textile"]),
                   ("region", "region", "région", ["North", "South", "East", "West", "Center"])],
          "since": ("contract_start", "started a contract", "ont commencé un contrat")},
         {"table": "dim_depot", "key": "depot_id", "n": 12, "label": ("depot_name", "depots", "entrepôts", "m"),
          "cats": [("country", "country", "pays", ["France", "Germany", "Spain", "Netherlands"])],
          "num": ("capacity_tons", "INTEGER", "capacity", "capacité", (100, 5000))},
     ]},
    {"name": "restaurant", "fact": "fact_orders", "fkey": "order_id", "count": ("orders", "commandes", "f"),
     "measures": [("bill", "REAL", "bill totals", "montants d'addition", (8, 220)),
                  ("tip", "REAL", "tips", "pourboires", (0, 30))],
     "date": ("dim_day", "day_key", "service_date"),
     "dims": [
         {"table": "dim_guest", "key": "guest_id", "n": 450, "label": ("guest_name", "guests", "clients", "m"),
          "cats": [("neighborhood", "neighborhood", "quartier", ["Old Town", "Harbor", "University", "Station", "Riverside"]),
                   ("loyalty_level", "loyalty level", "niveau de fidélité", ["None", "Silver", "Gold"])],
          "since": ("first_visit", "first visited", "sont venus pour la première fois")},
         {"table": "dim_dish", "key": "dish_id", "n": 50, "label": ("dish_name", "dishes", "plats", "m"),
          "cats": [("course", "course", "type de plat", ["Starter", "Main", "Dessert", "Drink"])],
          "num": ("menu_price", "REAL", "menu price", "prix à la carte", (3, 45))},
     ]},
    {"name": "gym", "fact": "fact_checkins", "fkey": "checkin_id", "count": ("check-ins", "passages", "m"),
     "measures": [("calories", "INTEGER", "calories burned", "calories brûlées", (80, 900)),
                  ("minutes", "INTEGER", "training minutes", "minutes d'entraînement", (15, 120))],
     "date": ("dim_date", "date_id", "date"),
     "dims": [
         {"table": "dim_athlete", "key": "athlete_id", "n": 300, "label": ("name", "athletes", "sportifs", "m"),
          "cats": [("club", "club", "club", ["Centre", "Nord", "Sud", "Est"]),
                   ("level", "level", "niveau", ["Beginner", "Intermediate", "Advanced"])],
          "since": ("member_since", "joined", "se sont inscrits")},
         {"table": "dim_session", "key": "session_id", "n": 30, "label": ("session_name", "sessions", "séances", "f"),
          "cats": [("discipline", "discipline", "discipline", ["Yoga", "Boxing", "Cycling", "Pilates", "CrossFit"])],
          "num": ("max_places", "INTEGER", "capacity", "capacité", (8, 40))},
     ]},
    {"name": "courses", "fact": "fact_enrollments", "fkey": "enrollment_id", "count": ("enrollments", "inscriptions", "f"),
     "measures": [("tuition", "REAL", "tuition fees", "frais de scolarité", (50, 1200)),
                  ("credits", "INTEGER", "credits", "crédits", (1, 10))],
     "date": ("dim_calendar", "calendar_id", "full_date"),
     "dims": [
         {"table": "dim_student", "key": "student_id", "n": 500, "label": ("name", "students", "étudiants", "m"),
          "cats": [("campus", "campus", "campus", ["Paris", "Lyon", "Quebec", "Brussels", "Dakar"]),
                   ("program", "program", "programme", ["Data", "Design", "Business", "Law"])],
          "since": ("enrolled_on", "enrolled", "se sont inscrits")},
         {"table": "dim_course", "key": "course_id", "n": 80, "label": ("course_title", "courses", "cours", "m"),
          "cats": [("department", "department", "département", ["Math", "Computing", "Economics", "Languages"])],
          "num": ("list_price", "REAL", "list price", "prix catalogue", (100, 2000))},
     ]},
]


def fr_det(gender: str, plural=True) -> str:
    return "les" if plural else ("le" if gender == "m" else "la")


def which(gender: str) -> str:
    return "Quels" if gender == "m" else "Quelles"


# ---------------------------------------------------------------- data
def build_database(domain: dict, rng: random.Random) -> tuple[sqlite3.Connection, str]:
    date_table, date_key, date_col = domain["date"]
    ddl = []
    for dim in domain["dims"]:
        cols = [f"    {dim['key']} INTEGER PRIMARY KEY", f"    {dim['label'][0]} TEXT NOT NULL"]
        cols += [f"    {c[0]} TEXT NOT NULL" for c in dim["cats"]]
        if dim.get("num"):
            cols.append(f"    {dim['num'][0]} {dim['num'][1]} NOT NULL")
        if dim.get("since"):
            cols.append(f"    {dim['since'][0]} TEXT NOT NULL")
        ddl.append(f"CREATE TABLE {dim['table']} (\n" + ",\n".join(cols) + "\n);")
    ddl.append(f"CREATE TABLE {date_table} (\n    {date_key} INTEGER PRIMARY KEY,\n    {date_col} TEXT NOT NULL,\n"
               "    year INTEGER NOT NULL,\n    quarter INTEGER NOT NULL,\n    month INTEGER NOT NULL,\n"
               "    month_name TEXT NOT NULL,\n    day_of_week TEXT NOT NULL,\n    is_weekend INTEGER NOT NULL\n);")
    fact_cols = [f"    {domain['fkey']} INTEGER PRIMARY KEY"]
    fact_cols += [f"    {d['key']} INTEGER NOT NULL REFERENCES {d['table']}({d['key']})" for d in domain["dims"]]
    fact_cols.append(f"    {date_key} INTEGER NOT NULL REFERENCES {date_table}({date_key})")
    fact_cols += [f"    {m[0]} {m[1]} NOT NULL" for m in domain["measures"]]
    ddl.append(f"CREATE TABLE {domain['fact']} (\n" + ",\n".join(fact_cols) + "\n);")
    rng.shuffle(ddl)  # table order varies so the model reads the schema, not a position
    schema = "\n".join(ddl)

    db = sqlite3.connect(":memory:")
    db.executescript(schema)
    for dim in domain["dims"]:
        rows = []
        for i in range(1, dim["n"] + 1):
            row = [i, f"{dim['label'][1].rstrip('s').title()} {i:03d}"]
            row += [rng.choice(c[3]) for c in dim["cats"]]
            if dim.get("num"):
                lo, hi = dim["num"][4]
                row.append(round(rng.uniform(lo, hi), 2) if dim["num"][1] == "REAL" else rng.randint(lo, hi))
            if dim.get("since"):
                row.append((dt.date(2023, 1, 1) + dt.timedelta(days=rng.randint(0, 900))).isoformat())
            db.execute(f"INSERT INTO {dim['table']} VALUES ({','.join('?' * len(row))})", row)
    day = dt.date(2023, 1, 1)
    keys = []
    while day <= dt.date(2025, 12, 31):
        key = int(day.strftime("%Y%m%d"))
        keys.append(key)
        db.execute(f"INSERT INTO {date_table} VALUES (?,?,?,?,?,?,?,?)",
                   (key, day.isoformat(), day.year, (day.month - 1) // 3 + 1, day.month,
                    day.strftime("%B"), day.strftime("%A"), int(day.weekday() >= 5)))
        day += dt.timedelta(days=1)
    weights = {d["table"]: [rng.random() ** 2 for _ in range(d["n"])] for d in domain["dims"]}
    for i in range(1, 6001):
        row = [i] + [rng.choices(range(1, d["n"] + 1), weights[d["table"]])[0] for d in domain["dims"]]
        row.append(rng.choice(keys))
        for m in domain["measures"]:
            lo, hi = m[4]
            row.append(round(rng.uniform(lo, hi), 2) if m[1] == "REAL" else rng.randint(lo, hi))
        db.execute(f"INSERT INTO {domain['fact']} VALUES ({','.join('?' * len(row))})", row)
    return db, schema


# ---------------------------------------------------------------- templates
def templates():
    """Each template: (name, fn(ctx, rng) -> (en, fr, sql) or None)."""
    out = []

    def t(fn):
        out.append((fn.__name__, fn))
        return fn

    def joins(ctx, *dims):
        f, fa = ctx["fact"], "f"
        parts = [f"FROM {f} AS {fa}"]
        for d in dims:
            parts.append(f"JOIN {d['table']} AS {d['alias']} ON {d['alias']}.{d['key']} = {fa}.{d['key']}")
        return " ".join(parts)

    def date_join(ctx):
        return f"JOIN {ctx['date'][0]} AS d ON d.{ctx['date'][1]} = f.{ctx['date'][1]}"

    @t
    def top_label_by_sum(ctx, rng):
        dim, m, y, n = rng.choice(ctx["dims"]), rng.choice(ctx["measures"]), rng.choice(YEARS), rng.choice((3, 5, 10))
        lab = dim["label"]
        en = rng.choice([f"Which {n} {lab[1]} had the highest total {m[2]} in {y}?",
                         f"Show the top {n} {lab[1]} by total {m[2]} in {y}, with the total.",
                         f"List the {n} {lab[1]} with the most {m[2]} in {y}."])
        fr = rng.choice([f"{which(lab[3])} sont les {n} {lab[2]} avec le total des {m[3]} le plus élevé en {y} ?",
                         f"Montre les {n} {lab[2]} avec le plus de {m[3]} en {y}, avec le total.",
                         f"Donne le top {n} des {lab[2]} selon le total des {m[3]} en {y}."])
        sql = (f"SELECT {dim['alias']}.{lab[0]}, ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} {joins(ctx, dim)} {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY {dim['alias']}.{dim['key']}, {dim['alias']}.{lab[0]} "
               f"ORDER BY total_{m[0]} DESC, {dim['alias']}.{dim['key']} ASC LIMIT {n}")
        return en, fr, sql

    @t
    def top_category_by_sum(ctx, rng):
        dim = rng.choice(ctx["dims"])
        cat, m, y = rng.choice(dim["cats"]), rng.choice(ctx["measures"]), rng.choice(YEARS)
        en = rng.choice([f"What was the total {m[2]} for each {cat[1]} in {y}?",
                         f"Break down {y} {m[2]} by {cat[1]}.",
                         f"Show total {m[2]} per {cat[1]} in {y}, highest first."])
        fr = rng.choice([f"Quel était le total des {m[3]} pour chaque {cat[2]} en {y} ?",
                         f"Répartis les {m[3]} de {y} par {cat[2]}.",
                         f"Montre le total des {m[3]} par {cat[2]} en {y}, du plus élevé au plus faible."])
        a = dim["alias"]
        sql = (f"SELECT {a}.{cat[0]}, ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} {joins(ctx, dim)} {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY {a}.{cat[0]} ORDER BY total_{m[0]} DESC")
        return en, fr, sql

    @t
    def monthly_total(ctx, rng):
        m, y = rng.choice(ctx["measures"]), rng.choice(YEARS)
        en = rng.choice([f"What were the total {m[2]} for each month of {y}, in calendar order?",
                         f"Show monthly {m[2]} in {y}.",
                         f"Give the {m[2]} per month for {y}."])
        fr = rng.choice([f"Quel était le total des {m[3]} pour chaque mois de {y}, dans l'ordre du calendrier ?",
                         f"Montre les {m[3]} mensuels en {y}.",
                         f"Donne les {m[3]} par mois pour {y}."])
        sql = (f"SELECT d.month, ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY d.month ORDER BY d.month ASC")
        return en, fr, sql

    @t
    def quarterly_count(ctx, rng):
        y, c = rng.choice(YEARS), ctx["count"]
        en = rng.choice([f"How many {c[0]} were there in each quarter of {y}?", f"Count {c[0]} by quarter for {y}."])
        fr = rng.choice([f"Combien de {c[1]} y a-t-il eu à chaque trimestre de {y} ?", f"Compte les {c[1]} par trimestre en {y}."])
        sql = (f"SELECT d.quarter, COUNT(*) AS {ctx['fact'].replace('fact_', '')}_count FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY d.quarter ORDER BY d.quarter ASC")
        return en, fr, sql

    @t
    def yearly_avg(ctx, rng):
        m = rng.choice(ctx["measures"])
        en = rng.choice([f"What was the average {m[2]} per {ctx['count'][0][:-1]} for each year?",
                         f"Show the yearly average of {m[2]}."])
        fr = rng.choice([f"Quelle était la moyenne des {m[3]} par année ?", f"Montre la moyenne annuelle des {m[3]}."])
        sql = (f"SELECT d.year, ROUND(AVG(f.{m[0]}), 2) AS average_{m[0]} FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"GROUP BY d.year ORDER BY d.year ASC")
        return en, fr, sql

    @t
    def distinct_entities(ctx, rng):
        dim, y = rng.choice(ctx["dims"]), rng.choice(YEARS)
        lab, c = dim["label"], ctx["count"]
        en = rng.choice([f"How many distinct {lab[1]} appear in {c[0]} from {y}?",
                         f"How many different {lab[1]} were involved in {y}?"])
        fr = rng.choice([f"Combien de {lab[2]} distincts apparaissent dans les {c[1]} de {y} ?",
                         f"Combien de {lab[2]} différents ont été concernés en {y} ?"])
        sql = (f"SELECT COUNT(DISTINCT f.{dim['key']}) AS {dim['key'].replace('_id', '')}_count FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"WHERE d.year = {y}")
        return en, fr, sql

    @t
    def filter_total(ctx, rng):
        dim = rng.choice(ctx["dims"])
        cat, m, y = rng.choice(dim["cats"]), rng.choice(ctx["measures"]), rng.choice(YEARS)
        value = rng.choice(cat[3])
        en = rng.choice([f"What were the total {m[2]} for {cat[1]} {value} in {y}?",
                         f"How much {m[2]} came from {value} ({cat[1]}) in {y}?"])
        fr = rng.choice([f"Quel était le total des {m[3]} pour {cat[2]} {value} en {y} ?",
                         f"Combien de {m[3]} pour {value} ({cat[2]}) en {y} ?"])
        sql = (f"SELECT ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} {joins(ctx, dim)} {date_join(ctx)} "
               f"WHERE {dim['alias']}.{cat[0]} = '{value}' AND d.year = {y}")
        return en, fr, sql

    @t
    def count_in_year(ctx, rng):
        y, c = rng.choice(YEARS), ctx["count"]
        weekend = rng.random() < 0.4
        if weekend:
            en = f"How many {c[0]} in {y} happened on a weekend?"
            fr = f"Combien de {c[1]} en {y} ont eu lieu un week-end ?"
            extra = " AND d.is_weekend = 1"
        else:
            en = rng.choice([f"How many {c[0]} were recorded in {y}?", f"Count the {c[0]} in {y}."])
            fr = rng.choice([f"Combien de {c[1]} ont été enregistrés en {y} ?" if c[2] == "m" else
                             f"Combien de {c[1]} ont été enregistrées en {y} ?", f"Compte les {c[1]} de {y}."])
            extra = ""
        sql = f"SELECT COUNT(*) AS total_count FROM {ctx['fact']} AS f {date_join(ctx)} WHERE d.year = {y}{extra}"
        return en, fr, sql

    @t
    def weekend_split(ctx, rng):
        m, y = rng.choice(ctx["measures"]), rng.choice(YEARS)
        en = f"Compare total {m[2]} on weekends and weekdays in {y}."
        fr = f"Compare le total des {m[3]} entre les week-ends et les jours de semaine en {y}."
        sql = (f"SELECT CASE WHEN d.is_weekend = 1 THEN 'Weekend' ELSE 'Weekday' END AS day_type, "
               f"ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY d.is_weekend ORDER BY d.is_weekend ASC")
        return en, fr, sql

    @t
    def day_of_week_total(ctx, rng):
        m, y = rng.choice(ctx["measures"]), rng.choice(YEARS)
        en = f"Show the total {m[2]} for each day of the week in {y}."
        fr = f"Montre le total des {m[3]} pour chaque jour de la semaine en {y}."
        sql = (f"SELECT d.day_of_week, ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY d.day_of_week ORDER BY total_{m[0]} DESC")
        return en, fr, sql

    @t
    def two_year_columns(ctx, rng):
        dim = rng.choice(ctx["dims"])
        cat, m = rng.choice(dim["cats"]), rng.choice(ctx["measures"])
        y1, y2 = sorted(rng.sample(YEARS, 2))
        a = dim["alias"]
        en = f"For each {cat[1]}, show the total {m[2]} in {y1} and in {y2} as two columns."
        fr = f"Pour chaque {cat[2]}, montre le total des {m[3]} en {y1} et en {y2} dans deux colonnes."
        sql = (f"SELECT {a}.{cat[0]}, ROUND(SUM(CASE WHEN d.year = {y1} THEN f.{m[0]} ELSE 0 END), 2) AS total_{y1}, "
               f"ROUND(SUM(CASE WHEN d.year = {y2} THEN f.{m[0]} ELSE 0 END), 2) AS total_{y2} "
               f"{joins(ctx, dim)} {date_join(ctx)} GROUP BY {a}.{cat[0]} ORDER BY {a}.{cat[0]} ASC")
        return en, fr, sql

    @t
    def dim_count_per_category(ctx, rng):
        dim = rng.choice(ctx["dims"])
        cat, lab = rng.choice(dim["cats"]), dim["label"]
        en = rng.choice([f"How many {lab[1]} are there in each {cat[1]}?", f"Count {lab[1]} per {cat[1]}."])
        fr = rng.choice([f"Combien de {lab[2]} y a-t-il dans chaque {cat[2]} ?", f"Compte les {lab[2]} par {cat[2]}."])
        sql = f"SELECT {cat[0]}, COUNT(*) AS {dim['key'].replace('_id', '')}_count FROM {dim['table']} GROUP BY {cat[0]} ORDER BY {cat[0]} ASC"
        return en, fr, sql

    @t
    def top_by_attribute(ctx, rng):
        dims = [d for d in ctx["dims"] if d.get("num")]
        if not dims:
            return None
        dim, n = rng.choice(dims), rng.choice((3, 5))
        lab, num = dim["label"], dim["num"]
        en = f"List the {n} {lab[1]} with the highest {num[2]}, with their {num[2]}."
        fr = f"Liste les {n} {lab[2]} avec {('le' if num[3] in ('prix', 'tarif horaire') else 'la')} {num[3]} la plus élevée, avec la valeur." \
            if num[3] not in ("prix", "tarif horaire") else f"Liste les {n} {lab[2]} avec le {num[3]} le plus élevé, avec la valeur."
        sql = f"SELECT {lab[0]}, {num[0]} FROM {dim['table']} ORDER BY {num[0]} DESC, {dim['key']} ASC LIMIT {n}"
        return en, fr, sql

    @t
    def avg_attribute_per_category(ctx, rng):
        dims = [d for d in ctx["dims"] if d.get("num")]
        if not dims:
            return None
        dim = rng.choice(dims)
        cat, num = rng.choice(dim["cats"]), dim["num"]
        en = f"What is the average {num[2]} of {dim['label'][1]} in each {cat[1]}?"
        fr = f"Quelle est la moyenne de {num[3]} des {dim['label'][2]} dans chaque {cat[2]} ?"
        sql = f"SELECT {cat[0]}, ROUND(AVG({num[0]}), 2) AS average_{num[0]} FROM {dim['table']} GROUP BY {cat[0]} ORDER BY {cat[0]} ASC"
        return en, fr, sql

    @t
    def no_activity(ctx, rng):
        dim, y = rng.choice(ctx["dims"]), rng.choice(YEARS)
        lab, c = dim["label"], ctx["count"]
        en = f"How many {lab[1]} had no {c[0]} at all in {y}?"
        fr = f"Combien de {lab[2]} n'avaient aucune activité ({c[1]}) en {y} ?"
        sql = (f"SELECT COUNT(*) AS {dim['key'].replace('_id', '')}_count FROM {dim['table']} WHERE {dim['key']} NOT IN "
               f"(SELECT f.{dim['key']} FROM {ctx['fact']} AS f {date_join(ctx)} WHERE d.year = {y})")
        return en, fr, sql

    @t
    def running_total(ctx, rng):
        m, y = rng.choice(ctx["measures"]), rng.choice(YEARS)
        en = f"Show the monthly {m[2]} and the running total for each month of {y}."
        fr = f"Montre les {m[3]} mensuels et le cumul pour chaque mois de {y}."
        sql = (f"WITH monthly AS (SELECT d.month, SUM(f.{m[0]}) AS total FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY d.month) SELECT month, ROUND(total, 2) AS total_{m[0]}, "
               f"ROUND(SUM(total) OVER (ORDER BY month), 2) AS running_total FROM monthly ORDER BY month ASC")
        return en, fr, sql

    @t
    def category_share(ctx, rng):
        dim = rng.choice(ctx["dims"])
        cat, m, y = rng.choice(dim["cats"]), rng.choice(ctx["measures"]), rng.choice(YEARS)
        value = rng.choice(cat[3])
        en = f"What percentage of {y} {m[2]} came from {cat[1]} {value}?"
        fr = f"Quel pourcentage des {m[3]} de {y} provient de {cat[2]} {value} ?"
        sql = (f"SELECT ROUND(100.0 * SUM(CASE WHEN {dim['alias']}.{cat[0]} = '{value}' THEN f.{m[0]} ELSE 0 END) / SUM(f.{m[0]}), 2) "
               f"AS percentage {joins(ctx, dim)} {date_join(ctx)} WHERE d.year = {y}")
        return en, fr, sql

    @t
    def best_per_group(ctx, rng):
        d1, d2 = ctx["dims"][0], ctx["dims"][1]
        if rng.random() < 0.5:
            d1, d2 = d2, d1
        cat1, cat2 = rng.choice(d1["cats"]), rng.choice(d2["cats"])
        m, y = rng.choice(ctx["measures"]), rng.choice(YEARS)
        en = f"For each {cat1[1]}, which {cat2[1]} had the highest total {m[2]} in {y}?"
        fr = f"Pour chaque {cat1[2]}, quel {cat2[2]} a eu le total des {m[3]} le plus élevé en {y} ?"
        a1, a2 = d1["alias"], d2["alias"]
        sql = (f"WITH totals AS (SELECT {a1}.{cat1[0]} AS g, {a2}.{cat2[0]} AS v, SUM(f.{m[0]}) AS total "
               f"{joins(ctx, d1, d2)} {date_join(ctx)} WHERE d.year = {y} GROUP BY {a1}.{cat1[0]}, {a2}.{cat2[0]}), "
               f"ranked AS (SELECT g, v, total, ROW_NUMBER() OVER (PARTITION BY g ORDER BY total DESC, v ASC) AS rn FROM totals) "
               f"SELECT g AS {cat1[0]}, v AS {cat2[0]}, ROUND(total, 2) AS total_{m[0]} FROM ranked WHERE rn = 1 ORDER BY g ASC")
        return en, fr, sql

    @t
    def largest_single(ctx, rng):
        m, y = rng.choice(ctx["measures"]), rng.choice(YEARS)
        c = ctx["count"]
        en = f"What was the largest single {m[2].rstrip('s')} value on one {c[0][:-1]} in {y}?"
        fr = f"Quelle a été la valeur maximale de {m[3]} sur un seul enregistrement en {y} ?"
        sql = f"SELECT MAX(f.{m[0]}) AS max_{m[0]} FROM {ctx['fact']} AS f {date_join(ctx)} WHERE d.year = {y}"
        return en, fr, sql

    @t
    def having_distinct(ctx, rng):
        d1, d2 = ctx["dims"][0], ctx["dims"][1]
        cat = rng.choice(d2["cats"])
        k, y = rng.randint(2, min(4, len(cat[3]))), rng.choice(YEARS)
        en = f"How many {d1['label'][1]} were linked to at least {k} different {cat[1]} values in {y}?"
        fr = f"Combien de {d1['label'][2]} étaient liés à au moins {k} valeurs différentes de {cat[2]} en {y} ?"
        sql = (f"SELECT COUNT(*) AS {d1['key'].replace('_id', '')}_count FROM (SELECT f.{d1['key']} {joins(ctx, d2)} {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY f.{d1['key']} HAVING COUNT(DISTINCT {d2['alias']}.{cat[0]}) >= {k})")
        return en, fr, sql

    @t
    def best_month(ctx, rng):
        m, y = rng.choice(ctx["measures"]), rng.choice(YEARS)
        en = f"Which month of {y} had the highest total {m[2]}, and what was the total?"
        fr = f"Quel mois de {y} a eu le total des {m[3]} le plus élevé, et quel était ce total ?"
        sql = (f"SELECT d.month, ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"WHERE d.year = {y} GROUP BY d.month ORDER BY total_{m[0]} DESC LIMIT 1")
        return en, fr, sql

    @t
    def signups_by_month(ctx, rng):
        dims = [d for d in ctx["dims"] if d.get("since")]
        dim, y = rng.choice(dims), rng.choice((2023, 2024))
        col, verb_en, verb_fr = dim["since"]
        en = f"How many {dim['label'][1]} {verb_en} in each month of {y}?"
        fr = f"Combien de {dim['label'][2]} {verb_fr} chaque mois de {y} ?"
        sql = (f"SELECT CAST(strftime('%m', {col}) AS INTEGER) AS month, COUNT(*) AS {dim['key'].replace('_id', '')}_count "
               f"FROM {dim['table']} WHERE strftime('%Y', {col}) = '{y}' GROUP BY month ORDER BY month ASC")
        return en, fr, sql

    @t
    def frequent_entities(ctx, rng):
        dim, y, n = rng.choice(ctx["dims"]), rng.choice(YEARS), rng.choice((3, 5))
        lab, c = dim["label"], ctx["count"]
        en = f"Which {n} {lab[1]} had the most {c[0]} in {y}, and how many?"
        fr = f"{which(lab[3])} sont les {n} {lab[2]} avec le plus de {c[1]} en {y}, et combien ?"
        a = dim["alias"]
        sql = (f"SELECT {a}.{lab[0]}, COUNT(*) AS activity_count {joins(ctx, dim)} {date_join(ctx)} WHERE d.year = {y} "
               f"GROUP BY {a}.{dim['key']}, {a}.{lab[0]} ORDER BY activity_count DESC, {a}.{dim['key']} ASC LIMIT {n}")
        return en, fr, sql

    @t
    def quarter_filter_group(ctx, rng):
        dim = rng.choice(ctx["dims"])
        cat, m = rng.choice(dim["cats"]), rng.choice(ctx["measures"])
        y, q = rng.choice(YEARS), rng.randint(1, 4)
        ordinal_en = ["first", "second", "third", "fourth"][q - 1]
        ordinal_fr = ["premier", "deuxième", "troisième", "quatrième"][q - 1]
        a = dim["alias"]
        en = f"What were the total {m[2]} for each {cat[1]} in the {ordinal_en} quarter of {y}?"
        fr = f"Quel était le total des {m[3]} pour chaque {cat[2]} au {ordinal_fr} trimestre {y} ?"
        sql = (f"SELECT {a}.{cat[0]}, ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} {joins(ctx, dim)} {date_join(ctx)} "
               f"WHERE d.year = {y} AND d.quarter = {q} GROUP BY {a}.{cat[0]} ORDER BY {a}.{cat[0]} ASC")
        return en, fr, sql

    @t
    def month_filter(ctx, rng):
        m, y, mo = rng.choice(ctx["measures"]), rng.choice(YEARS), rng.randint(1, 12)
        name_en = dt.date(2000, mo, 1).strftime("%B")
        en = f"What were the total {m[2]} in {name_en} {y}?"
        fr = f"Quel était le total des {m[3]} en {MONTHS_FR[mo - 1]} {y} ?"
        sql = (f"SELECT ROUND(SUM(f.{m[0]}), 2) AS total_{m[0]} FROM {ctx['fact']} AS f {date_join(ctx)} "
               f"WHERE d.year = {y} AND d.month = {mo}")
        return en, fr, sql

    return out


# ---------------------------------------------------------------- build
def context(domain: dict) -> dict:
    dims = []
    for dim in domain["dims"]:
        alias = dim["table"].replace("dim_", "")[0]
        if alias in ("f", "d"):
            alias = dim["table"].replace("dim_", "")[:2]
        dims.append({**dim, "alias": alias})
    return {"fact": domain["fact"], "measures": domain["measures"], "count": domain["count"],
            "date": domain["date"], "dims": dims}


def generate(per_domain: int, seed: int) -> dict[str, list[dict]]:
    rng = random.Random(seed)
    splits: dict[str, list[dict]] = {"train": [], "dev": []}
    stats = Counter()
    for domain in DOMAINS:
        db, schema = build_database(domain, random.Random(f"{seed}-{domain['name']}"))
        ctx = context(domain)
        seen = set()
        tries = 0
        made = 0
        tpl = templates()
        while made < per_domain and tries < per_domain * 20:
            tries += 1
            name, fn = rng.choice(tpl)
            built = fn(ctx, rng)
            if not built:
                continue
            en, fr, sql = built
            language = rng.choice(("en", "fr"))
            question = en if language == "en" else fr
            if (question, sql) in seen:
                continue
            try:
                rows = db.execute(sql).fetchmany(101)
            except sqlite3.Error as error:
                raise RuntimeError(f"{domain['name']}/{name}: {error}\n{sql}") from error
            if not rows or len(rows) > 100 or all(v is None for v in rows[0]):
                stats["rejected_rows"] += 1
                continue
            seen.add((question, sql))
            made += 1
            stats[f"template:{name}"] += 1
            stats[f"language:{language}"] += 1
            split = "dev" if domain["name"] in DEV_DOMAINS else "train"
            splits[split].append({
                "id": f"synth-{domain['name']}-{made:05d}",
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"Schema:\n{schema}\n\nQuestion: {question}"},
                    {"role": "assistant", "content": sql},
                ],
            })
        stats[f"domain:{domain['name']}"] = made
    print(json.dumps(dict(sorted(stats.items())), indent=1))
    return splits


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--per-domain", type=int, default=900)
    parser.add_argument("--public", type=int, default=1500, help="public examples mixed into train")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path, default=ROOT / "training" / "processed-v2")
    args = parser.parse_args()
    splits = generate(args.per_domain, args.seed)

    # Keep some general public SQL so the adapter does not forget simple queries.
    public = ROOT / "training" / "processed" / "train.jsonl"
    if args.public and public.exists():
        rows = [json.loads(line) for line in public.read_text(encoding="utf-8").splitlines()]
        random.Random(args.seed).shuffle(rows)
        splits["train"] += rows[:args.public]
    random.Random(args.seed).shuffle(splits["train"])
    args.out.mkdir(parents=True, exist_ok=True)
    for name, rows in splits.items():
        (args.out / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(f"{name}: {len(rows)} examples -> {args.out / (name + '.jsonl')}")

    # Guard: no holdout question text or warehouse table name may appear in training data.
    holdout = json.loads((ROOT / "eval" / "warehouse_cases.json").read_text(encoding="utf-8"))
    banned = {c["question_en"] for c in holdout} | {c["question_fr"] for c in holdout}
    for name, rows in splits.items():
        for row in rows:
            user = row["messages"][1]["content"]
            if row["id"].startswith("synth") and ("fact_sales" in user or "dim_product" in user or "dim_customer" in user):
                raise RuntimeError(f"Warehouse table leaked into {row['id']}")
            if any(q in user for q in banned):
                raise RuntimeError(f"Holdout question leaked into {row['id']}")
    print("Leakage check passed: no warehouse tables or holdout questions in synthetic data.")


if __name__ == "__main__":
    main()
