import os, sqlite3, secrets, sys, datetime
from functools import wraps
from flask import (Flask, render_template, request, redirect, url_for, session, flash, g, abort)
from werkzeug.security import generate_password_hash, check_password_hash
import adb_utils, predictor

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "phonescope.db")
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(16)

FIELDS = ["brand", "model", "android", "ram_gb", "storage_gb", "age_years", "imei", "imei_valid", "screen",
          "battery_level", "battery_temp", "battery_status", "battery_condition", "battery_health_pct",
          "battery_health_src", "cycle_count", "serial"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans(
  id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE, created_at TEXT,
  serial TEXT, brand TEXT, model TEXT, android TEXT, ram_gb INT, storage_gb INT, age_years INT,
  imei TEXT, imei_valid INT, screen TEXT, pta_status TEXT DEFAULT 'unknown',
  battery_level INT, battery_temp REAL, battery_status TEXT, battery_condition TEXT,
  battery_health_pct INT, battery_health_src TEXT, cycle_count INT,
  grade TEXT, predicted_price INT, price_low INT, price_high INT, price_source TEXT,
  final_price INT, notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT);
"""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d:
        d.close()


def init_db():
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM admins").fetchone():
        pw = os.environ.get("PHONESCOPE_ADMIN_PASS") or secrets.token_urlsafe(8)
        con.execute("INSERT INTO admins(username, password_hash) VALUES(?,?)", ("admin", generate_password_hash(pw)))
        print(f"\n  First run: admin login created\n  username: admin\n  password: {pw}\n  (change it inside the admin portal)\n")
    con.commit()
    con.close()


# ---------- helpers ----------
def csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals["csrf"] = csrf
app.jinja_env.filters["pkr"] = lambda v: "Rs " + format(int(v), ",") if v is not None else "-"


@app.before_request
def check_csrf():
    if request.method == "POST" and request.form.get("_csrf") != session.get("csrf"):
        abort(400, "Session expired. Go back and try again.")


def admin_required(f):
    @wraps(f)
    def wrap(*a, **k):
        if not session.get("admin"):
            return redirect(url_for("admin_login", next=request.path))
        return f(*a, **k)
    return wrap


def save_scan(d):
    price, low, high, src = predictor.predict(d)
    row = dict(d, token=secrets.token_hex(6), created_at=datetime.datetime.now().isoformat(timespec="seconds"),
               grade=predictor.grade(d), predicted_price=price, price_low=low, price_high=high, price_source=src,
               final_price=price)
    cols = ",".join(row)
    cur = db().execute(f"INSERT INTO scans({cols}) VALUES({','.join('?' * len(row))})", list(row.values()))
    db().commit()
    return row["token"]


def reprice(scan_id):
    r = db().execute("SELECT * FROM scans WHERE id=?", (scan_id,)).fetchone()
    price, low, high, src = predictor.predict(dict(r), r["pta_status"])
    db().execute("UPDATE scans SET predicted_price=?, price_low=?, price_high=?, price_source=?, final_price=?, grade=? WHERE id=?",
                 (price, low, high, src, price, predictor.grade(dict(r)), scan_id))
    db().commit()


# ---------- public portal ----------
@app.route("/")
def index():
    return render_template("index.html")


@app.post("/scan")
def scan():
    try:
        if request.form.get("demo"):
            data = adb_utils.demo_device()
        else:
            ready = [s for s, st in adb_utils.list_devices() if st == "device"]
            if not ready:
                flash("No phone found. Plug in the phone, turn on USB debugging, and tap Allow on the phone screen.", "error")
                return redirect(url_for("index"))
            data = adb_utils.collect(ready[0])
    except adb_utils.AdbError as e:
        flash(str(e), "error")
        return redirect(url_for("index"))
    except Exception as e:
        flash(f"Could not read this phone ({e}). Try again.", "error")
        return redirect(url_for("index"))
    return redirect(url_for("report", token=save_scan(data)))


def get_scan(token):
    r = db().execute("SELECT * FROM scans WHERE token=?", (token,)).fetchone()
    if not r:
        abort(404)
    return r


@app.route("/report/<token>")
def report(token):
    return render_template("report.html", s=get_scan(token))


@app.post("/report/<token>/imei")
def set_imei(token):
    s = get_scan(token)
    imei = "".join(c for c in request.form.get("imei", "") if c.isdigit())
    valid = 1 if adb_utils.luhn_valid(imei) else 0
    if not valid:
        flash("That IMEI is not valid. It must be 15 digits. Dial *#06# on the phone to see it.", "error")
    db().execute("UPDATE scans SET imei=?, imei_valid=? WHERE id=?", (imei, valid, s["id"]))
    db().commit()
    return redirect(url_for("report", token=token) + "#pta")


@app.post("/report/<token>/pta")
def set_pta(token):
    s = get_scan(token)
    status = request.form.get("status")
    if status in ("approved", "not_approved"):
        db().execute("UPDATE scans SET pta_status=? WHERE id=?", (status, s["id"]))
        db().commit()
        reprice(s["id"])
    return redirect(url_for("report", token=token) + "#pta")


# ---------- admin portal ----------
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        a = db().execute("SELECT * FROM admins WHERE username=?", (request.form.get("username", "").strip(),)).fetchone()
        if a and check_password_hash(a["password_hash"], request.form.get("password", "")):
            session.clear()
            session["admin"] = a["username"]
            return redirect(request.args.get("next") if (request.args.get("next") or "").startswith("/admin") else url_for("admin"))
        flash("Wrong username or password.", "error")
    return render_template("admin_login.html")


@app.post("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/admin")
@admin_required
def admin():
    q, day = request.args.get("q", "").strip(), request.args.get("day", "")
    sql, args = "SELECT * FROM scans WHERE 1=1", []
    if q:
        sql += " AND (brand LIKE ? OR model LIKE ? OR imei LIKE ? OR serial LIKE ?)"
        args += [f"%{q}%"] * 4
    if day:
        sql += " AND substr(created_at,1,10)=?"
        args.append(day)
    rows = db().execute(sql + " ORDER BY id DESC LIMIT 300", args).fetchall()
    today = datetime.date.today().isoformat()
    st = db().execute("""SELECT COUNT(*) n, COALESCE(SUM(pta_status='not_approved'),0) bad, COALESCE(AVG(final_price),0) avg
                         FROM scans WHERE substr(created_at,1,10)=?""", (today,)).fetchone()
    total = db().execute("SELECT COUNT(*) FROM scans").fetchone()[0]
    return render_template("admin.html", rows=rows, st=st, total=total, q=q, day=day, today=today)


@app.route("/admin/scan/<int:sid>", methods=["GET", "POST"])
@admin_required
def admin_edit(sid):
    s = db().execute("SELECT * FROM scans WHERE id=?", (sid,)).fetchone() or abort(404)
    if request.method == "POST":
        f = request.form
        ints = ["ram_gb", "storage_gb", "age_years", "battery_health_pct", "cycle_count", "final_price", "battery_level"]
        vals = {k: (int(f[k]) if f.get(k, "").strip().lstrip("-").isdigit() else None) for k in ints}
        vals.update({k: f.get(k, "").strip() for k in ["brand", "model", "android", "imei", "pta_status", "notes"]})
        vals["imei_valid"] = 1 if adb_utils.luhn_valid(vals["imei"]) else 0
        sets = ",".join(f"{k}=?" for k in vals)
        db().execute(f"UPDATE scans SET {sets} WHERE id=?", list(vals.values()) + [sid])
        db().commit()
        if f.get("reprice"):
            reprice(sid)
        flash("Saved changes.", "ok")
        return redirect(url_for("admin_edit", sid=sid))
    return render_template("admin_edit.html", s=s)


@app.post("/admin/scan/<int:sid>/delete")
@admin_required
def admin_delete(sid):
    db().execute("DELETE FROM scans WHERE id=?", (sid,))
    db().commit()
    flash("Record deleted.", "ok")
    return redirect(url_for("admin"))


@app.route("/admin/password", methods=["GET", "POST"])
@admin_required
def admin_password():
    if request.method == "POST":
        a = db().execute("SELECT * FROM admins WHERE username=?", (session["admin"],)).fetchone()
        new = request.form.get("new", "")
        if not check_password_hash(a["password_hash"], request.form.get("old", "")):
            flash("Current password is wrong.", "error")
        elif len(new) < 8:
            flash("New password must be at least 8 characters.", "error")
        else:
            db().execute("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(new), a["id"]))
            db().commit()
            flash("Password changed.", "ok")
            return redirect(url_for("admin"))
    return render_template("admin_password.html")


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
