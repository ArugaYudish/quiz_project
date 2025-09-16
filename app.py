from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_login import LoginManager, login_user, logout_user, login_required, current_user, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import random
from datetime import datetime, timedelta

DB = 'quiz.db'

app = Flask(__name__)
app.secret_key = 'ganti-dengan-secret-aman'
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

# ---------- Helpers ----------
def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cur = conn.cursor()
    # users, questions, choices, results
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        display_name TEXT,
        password_hash TEXT,
        created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        question TEXT
    );
    CREATE TABLE IF NOT EXISTS choices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        question_id INTEGER,
        choice_text TEXT,
        is_correct INTEGER DEFAULT 0,
        FOREIGN KEY(question_id) REFERENCES questions(id)
    );
    CREATE TABLE IF NOT EXISTS results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        score INTEGER,
        taken_at TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    """)
    conn.commit()
    conn.close()

# initialize DB and (optional) seed
init_db()

# seed sample questions if empty
def seed_questions():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) as c FROM questions")
    if cur.fetchone()["c"] == 0:
        qlist = [
            ("Apa singkatan dari HOF (fungsi tingkat tinggi) di Python?", [("Higher-Order Function",1),("High Order Format",0),("Hyper Output Function",0),("None",0)]),
            ("Manakah tipe data yang immutable?", [("List",0),("Dictionary",0),("Tuple",1),("Set",0)]),
            ("Metode khusus yang dipanggil saat inisialisasi objek?", [("__init__",1),("__start__",0),("__create__",0),("__new__",0)])
        ]
        for q, choices in qlist:
            cur.execute("INSERT INTO questions (question) VALUES (?)", (q,))
            qid = cur.lastrowid
            for text, correct in choices:
                cur.execute("INSERT INTO choices (question_id, choice_text, is_correct) VALUES (?, ?, ?)",
                            (qid, text, correct))
        conn.commit()
    conn.close()

seed_questions()

# ---------- Flask-Login user ----------
class User(UserMixin):
    def __init__(self, id_, username, display_name):
        self.id = id_
        self.username = username
        self.display_name = display_name

@login_manager.user_loader
def load_user(user_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        return User(row["id"], row["username"], row["display_name"])
    return None

# ---------- Routes ----------
@app.route('/')
def index():
    # simple 3-day forecast mock based on current date and random temps
    today = datetime.now()
    forecast = []
    for i in range(3):
        d = today + timedelta(days=i)
        forecast.append({
            "date": d.strftime("%Y-%m-%d"),
            "day_name": d.strftime("%A"),
            "temp_day": random.randint(22, 33),
            "temp_night": random.randint(16, 24),
            "desc": random.choice(["Cerah", "Berawan", "Hujan ringan"])
        })
    return render_template('index.html', forecast=forecast)

@app.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        display = request.form['display_name'].strip()
        password = request.form['password']
        if not username or not password:
            flash("Isi username dan password", "danger")
            return redirect(url_for('register'))
        conn = get_db()
        cur = conn.cursor()
        try:
            phash = generate_password_hash(password)
            cur.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                        (username, display, phash, datetime.now().isoformat()))
            conn.commit()
            flash("Pendaftaran berhasil. Silakan login.", "success")
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash("Username sudah terpakai. Gunakan username lain.", "danger")
        finally:
            conn.close()
    return render_template('register.html')

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE username = ?", (username,))
        row = cur.fetchone()
        conn.close()
        if row and check_password_hash(row["password_hash"], password):
            user = User(row["id"], row["username"], row["display_name"])
            login_user(user)
            flash("Login berhasil", "success")
            return redirect(url_for('index'))
        else:
            flash("Username atau password salah", "danger")
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash("Logout berhasil", "info")
    return redirect(url_for('index'))

@app.route('/profile')
@login_required
def profile():
    return render_template('profile.html')

# Start quiz: prepare randomized question order and store in session
@app.route('/start_quiz')
@login_required
def start_quiz():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id FROM questions")
    qids = [r["id"] for r in cur.fetchall()]
    random.shuffle(qids)
    session['quiz_qids'] = qids
    session['quiz_pos'] = 0
    session['quiz_score'] = 0
    return redirect(url_for('quiz'))

@app.route('/quiz', methods=['GET','POST'])
@login_required
def quiz():
    qids = session.get('quiz_qids')
    pos = session.get('quiz_pos', 0)
    score = session.get('quiz_score', 0)
    if not qids:
        flash("Mulai kuis dulu.", "warning")
        return redirect(url_for('index'))
    # finished?
    if pos >= len(qids):
        # store result
        conn = get_db()
        cur = conn.cursor()
        cur.execute("INSERT INTO results (user_id, score, taken_at) VALUES (?, ?, ?)",
                    (current_user.id, score, datetime.now().isoformat()))
        conn.commit()
        conn.close()
        return redirect(url_for('result'))
    qid = qids[pos]
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT question FROM questions WHERE id = ?", (qid,))
    q = cur.fetchone()
    cur.execute("SELECT id, choice_text FROM choices WHERE question_id = ? ORDER BY RANDOM()", (qid,))
    choices = cur.fetchall()
    conn.close()

    if request.method == 'POST':
        selected = request.form.get('choice')
        if selected:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT is_correct FROM choices WHERE id = ?", (selected,))
            row = cur.fetchone()
            conn.close()
            if row and row["is_correct"] == 1:
                score += 1
                session['quiz_score'] = score
        session['quiz_pos'] = pos + 1
        return redirect(url_for('quiz'))

    return render_template('quiz.html', question=q["question"], choices=choices, pos=pos+1, total=len(qids))

@app.route('/result')
@login_required
def result():
    score = session.get('quiz_score', 0)
    # optional: clear session quiz
    session.pop('quiz_qids', None)
    session.pop('quiz_pos', None)
    session.pop('quiz_score', None)
    return render_template('result.html', score=score)

@app.route('/leaderboard')
def leaderboard():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
      SELECT u.display_name, MAX(r.score) as best_score 
      FROM users u
      LEFT JOIN results r ON u.id = r.user_id
      GROUP BY u.id
      ORDER BY best_score DESC NULLS LAST, u.username LIMIT 20
    """)
    rows = cur.fetchall()
    conn.close()
    return render_template('leaderboard.html', rows=rows)

# run
if __name__ == '__main__':
    app.run(debug=True)
