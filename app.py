from flask import Flask, render_template, request, redirect, session, jsonify
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
from apscheduler.schedulers.background import BackgroundScheduler
from datetime import datetime
import smtplib
from email.mime.text import MIMEText
import requests
import threading

# ================= FLASK APP =================
app = Flask(__name__)
app.secret_key = "secret123"

# ================= DATABASE =================
def get_db():
    conn = sqlite3.connect(
        "database.db",
        timeout=30,
        check_same_thread=False
    )
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    return conn

def init_db():
    db = get_db()
    cur = db.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE,
        password TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS preferences (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        category TEXT,
        frequency TEXT,
        time TEXT,
        minute TEXT,
        last_sent TEXT
    )
    """)

    db.commit()
    db.close()

init_db()

# ================= CONFIG =================
EMAIL = "hlharshithgowda291@gmail.com"
EMAIL_PASSWORD = "ajbquoldkxvrmjea"   # Gmail app password
NEWS_API_KEY = "_______________________"

# 🔑 Groq API (direct, no env variable)
GROQ_API_KEY = "______________________________________"

# ================= LLM (GROQ) =================
def explain_with_llm(title, description):
    prompt = f"""
    Explain the following news in simple words.
    Do NOT add new facts.

    Title: {title}
    Description: {description}
    """

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    data = {
        "model": "llama-3.1-8b-instant",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.4
    }

    try:
        res = requests.post(url, headers=headers, json=data, timeout=20)
        if res.status_code == 200:
            return res.json()["choices"][0]["message"]["content"]
        return description
    except:
        return description

# ================= NEWS (GLOBAL) =================
def fetch_news(category):
    url = "https://newsapi.org/v2/everything"
    params = {
        "q": category if category else "India",
        "language": "en",
        
        "sortBy": "publishedAt",
        "apiKey": NEWS_API_KEY,
        "pageSize": 10
    }
    try:
        res = requests.get(url, params=params, timeout=10)
        return res.json().get("articles", [])
    except:
        return []

# ================= EMAIL =================
def send_email(to, category):
    print("📨 Sending email to:", to)

    news = fetch_news(category)
    if not news:
        print("❌ No news found")
        return

    body = f"""
📰 WORLD NEWS UPDATE
Category: {category.capitalize()}
Date: {datetime.now().strftime('%d %B %Y')}

----------------------------------
"""

    for i, article in enumerate(news, 1):
        title = article.get("title", "")
        description = article.get("description", "")
        link = article.get("url", "")

        explanation = explain_with_llm(title, description)

        body += f"""
{i}. {title}

{explanation}

Read more: {link}

----------------------------------
"""

    msg = MIMEText(body)
    msg["Subject"] = f"📰 {category.capitalize()} News Update"
    msg["From"] = EMAIL
    msg["To"] = to

    try:
        server = smtplib.SMTP("smtp.gmail.com", 587)
        server.starttls()
        server.login(EMAIL, EMAIL_PASSWORD)
        server.send_message(msg)
        server.quit()
        print("✅ Email sent successfully")
    except Exception as e:
        print("❌ Email error:", e)

# ================= SCHEDULER =================
def scheduler_job():
    now = datetime.now()
    now_time = now.strftime("%H:%M")
    now_minute = now.strftime("%M")
    today = now.strftime("%Y-%m-%d")
    current_hour = now.strftime("%Y-%m-%d %H")

    db = get_db()
    cur = db.cursor()

    cur.execute("""
    SELECT users.email, preferences.category, preferences.frequency,
           preferences.time, preferences.minute, preferences.last_sent,
           preferences.user_id
    FROM users
    JOIN preferences ON users.id = preferences.user_id
    """)

    rows = cur.fetchall()

    for email, category, freq, time, minute, last_sent, uid in rows:

        if freq == "daily" and time == now_time and last_sent != today:
            send_email(email, category)
            cur.execute("UPDATE preferences SET last_sent=? WHERE user_id=?",
                        (today, uid))

        elif freq == "hourly" and minute == now_minute and last_sent != current_hour:
            send_email(email, category)
            cur.execute("UPDATE preferences SET last_sent=? WHERE user_id=?",
                        (current_hour, uid))

    db.commit()
    db.close()

def start_scheduler():
    scheduler = BackgroundScheduler(daemon=True)
    scheduler.add_job(scheduler_job, "interval", seconds=30)
    scheduler.start()
    print("🚀 Scheduler started")

threading.Thread(target=start_scheduler).start()

# ================= ROUTES =================
@app.route("/")
def home():
    return redirect("/login")

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        data = request.json
        try:
            db = get_db()
            db.execute(
                "INSERT INTO users (email, password) VALUES (?,?)",
                (data["email"], generate_password_hash(data["password"]))
            )
            db.commit()
            db.close()
            return jsonify(success=True)
        except:
            return jsonify(success=False)
    return render_template("register.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        data = request.json
        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT id,password FROM users WHERE email=?", (data["email"],))
        user = cur.fetchone()
        db.close()

        if user and check_password_hash(user[1], data["password"]):
            session["user_id"] = user[0]
            return jsonify(success=True)
        return jsonify(success=False)

    return render_template("login.html")

@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect("/login")
    return render_template("dashboard.html")

@app.route("/save_preferences", methods=["POST"])
def save_preferences():
    data = request.json
    db = get_db()
    db.execute("""
    INSERT INTO preferences (user_id, category, frequency, time, minute, last_sent)
    VALUES (?,?,?,?,?,?)
    """, (
        session["user_id"],
        data["category"],
        data["frequency"],
        data.get("time"),
        data.get("minute"),
        None
    ))
    db.commit()
    db.close()
    return jsonify(success=True)

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

@app.route("/get_history")
def get_history():
    # 1. Security Check: Ensure user is logged in
    if "user_id" not in session:
        return jsonify(success=False, message="Unauthorized")

    db = get_db()
    cur = db.cursor()

    # 2. Query: Fetch all preferences for this user (Newest first)
    cur.execute("""
        SELECT category, frequency, time, minute, last_sent
        FROM preferences
        WHERE user_id = ?
        ORDER BY id DESC
    """, (session["user_id"],))
    
    rows = cur.fetchall()
    db.close()

    # 3. Format data into a list of dictionaries
    history = []
    for row in rows:
        history.append({
            "category": row[0],
            "frequency": row[1],
            # Use safe defaults if time/minute are None
            "time": row[2] if row[2] else "-", 
            "minute": row[3] if row[3] else "-",
            "last_sent": row[4] if row[4] else "Pending"
        })

    # 4. Return as JSON
    return jsonify(success=True, history=history)

# ================= MAIN =================
if __name__ == "__main__":
    app.run(debug=False, use_reloader=False)
