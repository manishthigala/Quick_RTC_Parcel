from flask import Flask, render_template, request, redirect, url_for, session
import sqlite3
import datetime
import random

app = Flask(__name__)
app.secret_key = "quick_rtc_parcel_secret"

# ---------------- DATABASE ----------------
def get_db():
    conn = sqlite3.connect("users.db")
    conn.row_factory = sqlite3.Row
    return conn


def create_users_table():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT,
            username TEXT,
            password TEXT
        )
    """)
    conn.commit()
    conn.close()


def create_parcels_table():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS parcels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_username TEXT,
            customer_name TEXT,
            source TEXT,
            destination TEXT,
            weight REAL,
            amount REAL,
            status TEXT,
            created_at TEXT,
            pickup_otp TEXT,
            receiver_otp TEXT,
            handover_otp TEXT,
            pickup_confirmed_at TEXT
        )
    """)
    conn.commit()
    conn.close()


def add_missing_columns():
    """Adds new columns safely without deleting old data."""
    conn = get_db()
    cur = conn.cursor()

    cols = [row["name"] for row in cur.execute("PRAGMA table_info(parcels)").fetchall()]

    if "received_at_counter_at" not in cols:
        cur.execute("ALTER TABLE parcels ADD COLUMN received_at_counter_at TEXT")

    if "delivered_at" not in cols:
        cur.execute("ALTER TABLE parcels ADD COLUMN delivered_at TEXT")

    conn.commit()
    conn.close()


create_users_table()
create_parcels_table()
add_missing_columns()

# ---------------- INDEX ----------------
@app.route("/")
def index():
    return render_template("index.html")

# ---------------- CUSTOMER AUTH ----------------
@app.route("/customer/login", methods=["GET", "POST"])
def customer_login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE role='customer' AND username=? AND password=?",
            (username, password)
        ).fetchone()
        conn.close()

        if user:
            session["customer_username"] = username
            return redirect(url_for("customer_home"))
        return "Invalid Login"

    return render_template("customer/login.html")


@app.route("/customer/register", methods=["GET", "POST"])
def customer_register():
    if request.method == "POST":
        conn = get_db()
        conn.execute(
            "INSERT INTO users (role, username, password) VALUES ('customer', ?, ?)",
            (request.form["username"], request.form["password"])
        )
        conn.commit()
        conn.close()
        return redirect(url_for("customer_login"))

    return render_template("customer/register.html")


@app.route("/customer/logout")
def customer_logout():
    session.pop("customer_username", None)
    return redirect(url_for("index"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


# ---------------- CUSTOMER ----------------
@app.route("/customer/home")
def customer_home():
    if "customer_username" not in session:
        return redirect(url_for("customer_login"))
    return render_template("customer/home.html")


# ✅ UPDATED BOOKING FLOW:
# calc -> show amount without clearing (your booking.html must use request.form.get)
# confirm -> create parcel with status PENDING_PAYMENT -> go to /customer/payment/<pid>
# payment page -> "I Have Paid" -> /customer/booking/success/<pid> -> sets status PENDING -> conductor can see
@app.route("/customer/booking", methods=["GET", "POST"])
def customer_booking():
    if "customer_username" not in session:
        return redirect(url_for("customer_login"))

    amount = None
    error = None

    if request.method == "POST":
        action = request.form.get("action", "calc")

        name = request.form.get("customer_name", "").strip()
        source = request.form.get("source", "").strip()
        destination = request.form.get("destination", "").strip()
        weight_raw = request.form.get("weight", "").strip()

        # Safe float parse
        try:
            weight = float(weight_raw)
        except:
            weight = 0.0

        if not name or not source or not destination:
            error = "Please fill all details."
            return render_template("customer/booking.html", amount=amount, error=error)

        if weight <= 0 or weight > 2:
            error = "Max 2kg allowed (minimum 0.1kg)."
            return render_template("customer/booking.html", amount=amount, error=error)

        amount = round(50 + (weight * 30), 2)

        # Calculate only
        if action == "calc":
            return render_template("customer/booking.html", amount=amount, error=None)

        # Confirm -> create parcel then go to payment page
        pickup_otp = str(random.randint(100000, 999999))
        receiver_otp = str(random.randint(100000, 999999))

        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO parcels
            (customer_username, customer_name, source, destination, weight, amount,
             status, created_at, pickup_otp, receiver_otp)
            VALUES (?, ?, ?, ?, ?, ?, 'PENDING_PAYMENT', ?, ?, ?)
        """, (
            session["customer_username"], name, source, destination,
            weight, amount,
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            pickup_otp, receiver_otp
        ))
        pid = cur.lastrowid
        conn.commit()
        conn.close()

        return redirect(url_for("customer_payment", pid=pid))

    return render_template("customer/booking.html", amount=amount, error=error)


@app.route("/customer/payment/<int:pid>")
def customer_payment(pid):
    if "customer_username" not in session:
        return redirect(url_for("customer_login"))

    conn = get_db()
    parcel = conn.execute("""
        SELECT * FROM parcels
        WHERE id=? AND customer_username=?
    """, (pid, session["customer_username"])).fetchone()
    conn.close()

    if not parcel:
        return "Payment link invalid", 404

    return render_template("customer/payment.html",
                           parcel_id=pid,
                           amount=parcel["amount"])


@app.route("/customer/booking/success/<int:pid>")
def customer_booking_success(pid):
    if "customer_username" not in session:
        return redirect(url_for("customer_login"))

    conn = get_db()
    parcel = conn.execute("""
        SELECT * FROM parcels
        WHERE id=? AND customer_username=?
    """, (pid, session["customer_username"])).fetchone()

    if not parcel:
        conn.close()
        return "Booking not found", 404

    # After "I Have Paid" -> allow conductor to see request
    conn.execute("UPDATE parcels SET status='PENDING' WHERE id=?", (pid,))
    conn.commit()

    updated = conn.execute("SELECT * FROM parcels WHERE id=?", (pid,)).fetchone()
    conn.close()

    return render_template("customer/booking_successfull.html",
                           parcel_id=pid,
                           destination=updated["destination"])


@app.route("/customer/guidelines")
def customer_guidelines():
    return render_template("customer/guidelines.html")


@app.route("/customer/invoice/<int:pid>")
def customer_invoice(pid):
    conn = get_db()
    parcel = conn.execute("SELECT * FROM parcels WHERE id=?", (pid,)).fetchone()
    conn.close()
    return render_template("customer/invoice.html", parcel=parcel)


@app.route("/customer/mybookings")
def customer_mybookings():
    if "customer_username" not in session:
        return redirect(url_for("customer_login"))

    status = request.args.get("status", "ALL").strip().upper()

    base_sql = """
        SELECT * FROM parcels
        WHERE customer_username=?
    """
    params = [session["customer_username"]]

    if status == "ALL":
        pass
    elif status == "IN_TRANSIT":
        base_sql += " AND status IN ('ACCEPTED','PICKED_UP','RECEIVED_AT_COUNTER') "
    else:
        base_sql += " AND status = ? "
        params.append(status)

    base_sql += " ORDER BY id DESC "

    conn = get_db()
    parcels = conn.execute(base_sql, params).fetchall()
    conn.close()

    return render_template(
        "customer/mybookings.html",
        parcels=parcels,
        username=session["customer_username"],
        selected_filter=status
    )


@app.route("/customer/rejected")
def customer_rejected():
    if "customer_username" not in session:
        return redirect(url_for("customer_login"))

    conn = get_db()
    parcels = conn.execute("""
        SELECT * FROM parcels
        WHERE customer_username=? AND status='REJECTED'
    """, (session["customer_username"],)).fetchall()
    conn.close()

    return render_template("customer/rejected.html",
                           parcels=parcels,
                           username=session["customer_username"])


# ✅ UPDATED: block tracking only before payment (PENDING_PAYMENT)
@app.route("/customer/track", methods=["GET", "POST"])
def customer_track():
    parcel = None
    error = None

    if request.method == "POST":
        bid = request.form.get("booking_id", "").strip()
        otp = request.form.get("receiver_otp", "").strip()

        conn = get_db()
        if bid:
            parcel = conn.execute("""
                SELECT * FROM parcels
                WHERE id=? AND status NOT IN ('PENDING_PAYMENT')
            """, (bid,)).fetchone()
        elif otp:
            parcel = conn.execute("""
                SELECT * FROM parcels
                WHERE receiver_otp=? AND status NOT IN ('PENDING_PAYMENT')
            """, (otp,)).fetchone()
        conn.close()

        if not parcel:
            error = "Parcel not found or payment not completed yet"

    return render_template("customer/track.html", parcel=parcel, error=error)


@app.route("/customer/track/<int:pid>")
def customer_track_id(pid):
    if "customer_username" not in session:
        return redirect(url_for("customer_login"))

    conn = get_db()
    parcel = conn.execute("""
        SELECT * FROM parcels
        WHERE id=? AND customer_username=?
    """, (pid, session["customer_username"])).fetchone()
    conn.close()

    if not parcel:
        return render_template("customer/track.html", parcel=None, error="Parcel not found")

    # Block viewing details before payment
    if parcel["status"] == "PENDING_PAYMENT":
        return render_template("customer/track.html", parcel=None, error="Payment not completed yet")

    return render_template("customer/track.html", parcel=parcel, error=None)


# ---------------- CONDUCTOR ----------------
@app.route("/conductor/home")
def conductor_home():
    return render_template("conductor/home.html")


@app.route("/conductor/requests")
def conductor_requests():
    conn = get_db()
    parcels = conn.execute("SELECT * FROM parcels WHERE status='PENDING'").fetchall()
    conn.close()
    return render_template("conductor/requests.html", parcels=parcels)


@app.route("/conductor/accept/<int:pid>", methods=["POST"])
def conductor_accept(pid):
    conn = get_db()
    conn.execute("UPDATE parcels SET status='ACCEPTED' WHERE id=?", (pid,))
    conn.commit()
    conn.close()
    return redirect(url_for("conductor_requests"))


@app.route("/conductor/reject/<int:pid>", methods=["POST"])
def conductor_reject(pid):
    conn = get_db()
    conn.execute("UPDATE parcels SET status='REJECTED' WHERE id=?", (pid,))
    conn.commit()
    conn.close()
    return redirect(url_for("conductor_requests"))


@app.route("/conductor/accepted")
def conductor_accepted():
    conn = get_db()
    parcels = conn.execute(
        "SELECT * FROM parcels WHERE status IN ('ACCEPTED','PICKED_UP')"
    ).fetchall()
    conn.close()
    return render_template("conductor/accepted.html", parcels=parcels)


@app.route("/conductor/rejected")
def conductor_rejected():
    conn = get_db()
    parcels = conn.execute("SELECT * FROM parcels WHERE status='REJECTED'").fetchall()
    conn.close()
    return render_template("conductor/rejected.html", parcels=parcels)


@app.route("/conductor/confirm_pickup/<int:pid>", methods=["POST"])
def conductor_confirm_pickup(pid):
    entered = request.form["pickup_otp"]

    conn = get_db()
    parcel = conn.execute("SELECT * FROM parcels WHERE id=?", (pid,)).fetchone()

    if parcel and entered == parcel["pickup_otp"]:
        handover_otp = str(random.randint(100000, 999999))
        conn.execute("""
            UPDATE parcels
            SET status='PICKED_UP',
                handover_otp=?,
                pickup_confirmed_at=?
            WHERE id=?
        """, (
            handover_otp,
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            pid
        ))
        conn.commit()

    conn.close()
    return redirect(url_for("conductor_accepted"))


# ---------------- COUNTER ----------------
@app.route("/counter/home")
def counter_home():
    return render_template("counter/home.html")


@app.route("/counter/incoming")
def counter_incoming():
    conn = get_db()
    parcels = conn.execute("""
        SELECT * FROM parcels
        WHERE status='PICKED_UP'
        ORDER BY id DESC
    """).fetchall()
    conn.close()

    msg = session.pop("counter_msg", None)
    msg_type = session.pop("counter_msg_type", None)

    return render_template("counter/incoming.html", parcels=parcels, msg=msg, msg_type=msg_type)


@app.route("/counter/receive/<int:pid>", methods=["POST"])
def counter_receive(pid):
    entered_otp = request.form.get("handover_otp", "").strip()

    if not entered_otp.isdigit() or len(entered_otp) != 6:
        session["counter_msg"] = "Enter valid 6-digit Handover OTP."
        session["counter_msg_type"] = "error"
        return redirect(url_for("counter_incoming"))

    conn = get_db()
    parcel = conn.execute("""
        SELECT * FROM parcels
        WHERE id=? AND status='PICKED_UP'
    """, (pid,)).fetchone()

    if parcel and entered_otp == parcel["handover_otp"]:
        conn.execute("""
            UPDATE parcels
            SET status='RECEIVED_AT_COUNTER',
                received_at_counter_at=?
            WHERE id=?
        """, (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), pid))
        conn.commit()
        session["counter_msg"] = f"OTP Verified ✅ Parcel ID {pid} marked as RECEIVED_AT_COUNTER."
        session["counter_msg_type"] = "success"
    else:
        session["counter_msg"] = "Invalid Handover OTP ❌"
        session["counter_msg_type"] = "error"

    conn.close()
    return redirect(url_for("counter_incoming"))


@app.route("/counter/verify_otp", methods=["GET"])
def counter_verify_otp_page():
    msg = session.pop("counter_verify_msg", None)
    msg_type = session.pop("counter_verify_msg_type", None)
    parcel = session.pop("counter_verify_parcel", None)

    return render_template("counter/verify_otp.html", msg=msg, msg_type=msg_type, parcel=parcel)


@app.route("/counter/verify-receiver-otp", methods=["POST"])
def counter_verify_receiver_otp():
    booking_id = request.form.get("booking_id", "").strip()
    receiver_otp = request.form.get("receiver_otp", "").strip()

    if not booking_id.isdigit():
        session["counter_verify_msg"] = "❌ Enter valid Booking ID."
        session["counter_verify_msg_type"] = "error"
        return redirect(url_for("counter_verify_otp_page"))

    if (not receiver_otp.isdigit()) or len(receiver_otp) != 6:
        session["counter_verify_msg"] = "❌ Enter valid 6-digit Receiver OTP."
        session["counter_verify_msg_type"] = "error"
        return redirect(url_for("counter_verify_otp_page"))

    pid = int(booking_id)

    conn = get_db()
    parcel = conn.execute("SELECT * FROM parcels WHERE id=?", (pid,)).fetchone()

    if not parcel:
        conn.close()
        session["counter_verify_msg"] = "❌ Booking not found."
        session["counter_verify_msg_type"] = "error"
        return redirect(url_for("counter_verify_otp_page"))

    if parcel["status"] == "DELIVERED":
        conn.close()
        session["counter_verify_msg"] = "✅ This parcel is already DELIVERED."
        session["counter_verify_msg_type"] = "success"
        session["counter_verify_parcel"] = dict(parcel)
        return redirect(url_for("counter_verify_otp_page"))

    if parcel["status"] != "RECEIVED_AT_COUNTER":
        conn.close()
        session["counter_verify_msg"] = f"❌ Parcel status is {parcel['status']}. Not ready for delivery."
        session["counter_verify_msg_type"] = "error"
        session["counter_verify_parcel"] = dict(parcel)
        return redirect(url_for("counter_verify_otp_page"))

    if receiver_otp != parcel["receiver_otp"]:
        conn.close()
        session["counter_verify_msg"] = "❌ Invalid Receiver OTP."
        session["counter_verify_msg_type"] = "error"
        session["counter_verify_parcel"] = dict(parcel)
        return redirect(url_for("counter_verify_otp_page"))

    conn.execute("""
        UPDATE parcels
        SET status='DELIVERED',
            delivered_at=?
        WHERE id=?
    """, (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), pid))
    conn.commit()

    updated = conn.execute("SELECT * FROM parcels WHERE id=?", (pid,)).fetchone()
    conn.close()

    session["counter_verify_msg"] = f"✅ OTP Verified! Parcel #{pid} marked as DELIVERED."
    session["counter_verify_msg_type"] = "success"
    session["counter_verify_parcel"] = dict(updated)

    return redirect(url_for("counter_verify_otp_page"))


@app.route("/counter/history")
def counter_history():
    conn = get_db()
    parcels = conn.execute("""
        SELECT * FROM parcels
        WHERE status IN ('RECEIVED_AT_COUNTER','DELIVERED')
        ORDER BY id DESC
    """).fetchall()
    conn.close()
    return render_template("counter/history.html", parcels=parcels)


# ---------------- RUN ----------------
if __name__ == "__main__":
    app.run(debug=True)
