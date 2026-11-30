from flask import Flask, render_template, request, redirect, url_for
import os
import sqlite3
from datetime import datetime

app = Flask(__name__)
DB_NAME = "smartfit.db"

def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def ensure_column(cursor, table, column, col_def):
    existing = [row[1] for row in cursor.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")

def init_db():
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS bmi_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            weight REAL,
            height REAL,
            bmi REAL,
            category TEXT,
            date TEXT
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS workouts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exercise TEXT,
            sets INTEGER,
            reps INTEGER,
            weight_kg REAL DEFAULT 0,
            completed INTEGER DEFAULT 0,
            date TEXT
        )
    ''')
    ensure_column(cursor, "workouts", "weight_kg", "REAL DEFAULT 0")
    ensure_column(cursor, "workouts", "completed", "INTEGER DEFAULT 0")

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS nutrition (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            food_item TEXT,
            calories INTEGER,
            meal_type TEXT,
            protein_g REAL DEFAULT 0,
            carbs_g REAL DEFAULT 0,
            fats_g REAL DEFAULT 0,
            date TEXT
        )
    ''')
    ensure_column(cursor, "nutrition", "protein_g", "REAL DEFAULT 0")
    ensure_column(cursor, "nutrition", "carbs_g", "REAL DEFAULT 0")
    ensure_column(cursor, "nutrition", "fats_g", "REAL DEFAULT 0")

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS goals (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            target_weight REAL,
            calorie_goal INTEGER
        )
    ''')
    cursor.execute('''
        INSERT OR IGNORE INTO goals (id, target_weight, calorie_goal)
        VALUES (1, 68.0, 2200)
    ''')

    conn.commit()
    conn.close()

init_db()

def get_goals(conn):
    row = conn.execute('SELECT * FROM goals WHERE id = 1').fetchone()
    return {
        'target_weight': row['target_weight'] if row else 68.0,
        'calorie_goal': row['calorie_goal'] if row else 2200
    }

def calc_fitness_score(latest_bmi, workout_count, completed_count, total_calories, calorie_goal):
    score = 20  # Base score for active tracking

    if latest_bmi:
        bmi_val = latest_bmi['bmi']
        if 18.5 <= bmi_val <= 24.9:
            score += 25
        elif 17.5 <= bmi_val < 18.5 or 25.0 <= bmi_val <= 29.9:
            score += 15
        else:
            score += 8

    if workout_count > 0:
        completion_ratio = completed_count / workout_count
        score += round(25 * completion_ratio)

    if calorie_goal > 0 and total_calories > 0:
        ratio = total_calories / calorie_goal
        if 0.65 <= ratio <= 1.1:
            score += 30
        elif 0.35 <= ratio < 0.65 or 1.1 < ratio <= 1.3:
            score += 18
        else:
            score += 8

    return min(100, max(0, score))

@app.route('/')
def home():
    conn = get_db()
    latest_bmi = conn.execute('SELECT * FROM bmi_history ORDER BY id DESC LIMIT 1').fetchone()
    workouts = conn.execute('SELECT * FROM workouts').fetchall()
    meals = conn.execute('SELECT * FROM nutrition').fetchall()
    goals = get_goals(conn)
    conn.close()

    workout_count = len(workouts)
    completed_count = sum(1 for w in workouts if w['completed'])
    total_calories = sum(m['calories'] for m in meals)
    total_protein = round(sum(m['protein_g'] or 0 for m in meals), 1)
    remaining_calories = goals['calorie_goal'] - total_calories

    fitness_score = calc_fitness_score(
        latest_bmi, workout_count, completed_count, total_calories, goals['calorie_goal']
    )

    return render_template(
        'index.html',
        active_page='dashboard',
        latest_bmi=latest_bmi,
        workout_count=workout_count,
        completed_count=completed_count,
        total_calories=total_calories,
        total_protein=total_protein,
        calorie_goal=goals['calorie_goal'],
        remaining_calories=remaining_calories,
        target_weight=goals['target_weight'],
        fitness_score=fitness_score
    )

@app.route('/bmi', methods=['GET', 'POST'])
def bmi():
    result = None
    category = None

    if request.method == 'POST':
        weight = float(request.form['weight'])
        height_cm = float(request.form['height'])
        height_m = height_cm / 100

        if height_m > 0:
            result = round(weight / (height_m * height_m), 2)

            if result < 18.5:
                category = 'Underweight'
            elif result < 25:
                category = 'Normal weight'
            elif result < 30:
                category = 'Overweight'
            else:
                category = 'Obesity range'

            conn = get_db()
            conn.execute(
                'INSERT INTO bmi_history (weight, height, bmi, category, date) VALUES (?, ?, ?, ?, ?)',
                (weight, height_cm, result, category, datetime.now().strftime("%Y-%m-%d %H:%M"))
            )
            conn.commit()
            conn.close()

    return render_template('bmi.html', active_page='bmi', result=result, category=category)

@app.route('/workout', methods=['GET', 'POST'])
def workout():
    conn = get_db()
    if request.method == 'POST':
        exercise = request.form['exercise'].strip()
        sets = int(request.form['sets'])
        reps = int(request.form['reps'])
        weight_raw = request.form.get('weight_kg', '').strip()
        weight_kg = float(weight_raw) if weight_raw else 0.0

        conn.execute(
            'INSERT INTO workouts (exercise, sets, reps, weight_kg, completed, date) VALUES (?, ?, ?, ?, 0, ?)',
            (exercise, sets, reps, weight_kg, datetime.now().strftime("%Y-%m-%d"))
        )
        conn.commit()
        conn.close()
        return redirect(url_for('workout'))

    rows = conn.execute('SELECT * FROM workouts ORDER BY id DESC').fetchall()
    conn.close()

    workouts = []
    total_volume = 0.0
    completed_count = 0

    for w in rows:
        w_dict = dict(w)
        wt = float(w_dict.get('weight_kg') or 0.0)
        vol = (w_dict['sets'] * w_dict['reps'] * wt) if wt > 0 else (w_dict['sets'] * w_dict['reps'])
        w_dict['volume'] = round(vol, 1)
        w_dict['vol_unit'] = 'kg' if wt > 0 else 'reps'
        total_volume += vol
        if w_dict.get('completed'):
            completed_count += 1
        workouts.append(w_dict)

    return render_template(
        'workout.html',
        active_page='workout',
        workouts=workouts,
        total_volume=round(total_volume, 1),
        completed_count=completed_count,
        total_count=len(workouts)
    )

@app.route('/toggle_workout/<int:id>')
def toggle_workout(id):
    conn = get_db()
    row = conn.execute('SELECT completed FROM workouts WHERE id = ?', (id,)).fetchone()
    if row:
        new_val = 0 if row['completed'] else 1
        conn.execute('UPDATE workouts SET completed = ? WHERE id = ?', (new_val, id))
        conn.commit()
    conn.close()
    return redirect(url_for('workout'))

@app.route('/delete_workout/<int:id>')
def delete_workout(id):
    conn = get_db()
    conn.execute('DELETE FROM workouts WHERE id = ?', (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('workout'))

@app.route('/nutrition', methods=['GET', 'POST'])
def nutrition():
    conn = get_db()
    if request.method == 'POST':
        if request.form.get('form_type') == 'calorie_goal':
            new_goal = int(request.form['calorie_goal'])
            conn.execute('UPDATE goals SET calorie_goal = ? WHERE id = 1', (new_goal,))
            conn.commit()
            conn.close()
            return redirect(url_for('nutrition'))

        food_item = request.form['food_item'].strip()
        calories = int(request.form['calories'])
        meal_type = request.form['meal_type']
        protein_g = float(request.form.get('protein_g') or 0)
        carbs_g = float(request.form.get('carbs_g') or 0)
        fats_g = float(request.form.get('fats_g') or 0)

        conn.execute(
            '''INSERT INTO nutrition (food_item, calories, meal_type, protein_g, carbs_g, fats_g, date)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            (food_item, calories, meal_type, protein_g, carbs_g, fats_g, datetime.now().strftime("%Y-%m-%d"))
        )
        conn.commit()
        conn.close()
        return redirect(url_for('nutrition'))

    meals = conn.execute('SELECT * FROM nutrition ORDER BY id DESC').fetchall()
    goals = get_goals(conn)
    conn.close()

    total_calories = sum(m['calories'] for m in meals)
    total_protein = round(sum(m['protein_g'] or 0 for m in meals), 1)
    total_carbs = round(sum(m['carbs_g'] or 0 for m in meals), 1)
    total_fats = round(sum(m['fats_g'] or 0 for m in meals), 1)

    calorie_goal = goals['calorie_goal']
    remaining_calories = calorie_goal - total_calories
    calorie_pct = min(100, round((total_calories / calorie_goal) * 100, 1)) if calorie_goal > 0 else 0

    return render_template(
        'nutrition.html',
        active_page='nutrition',
        meals=meals,
        total_calories=total_calories,
        total_protein=total_protein,
        total_carbs=total_carbs,
        total_fats=total_fats,
        calorie_goal=calorie_goal,
        remaining_calories=remaining_calories,
        calorie_pct=calorie_pct
    )

@app.route('/delete_meal/<int:id>')
def delete_meal(id):
    conn = get_db()
    conn.execute('DELETE FROM nutrition WHERE id = ?', (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('nutrition'))

@app.route('/progress', methods=['GET', 'POST'])
def progress():
    conn = get_db()
    if request.method == 'POST':
        target_weight = float(request.form['target_weight'])
        conn.execute('UPDATE goals SET target_weight = ? WHERE id = 1', (target_weight,))
        conn.commit()
        conn.close()
        return redirect(url_for('progress'))

    history = conn.execute('SELECT * FROM bmi_history ORDER BY id DESC').fetchall()
    goals = get_goals(conn)
    conn.close()

    target_weight = goals['target_weight']
    current_weight = history[0]['weight'] if history else None
    weight_diff = round(current_weight - target_weight, 1) if current_weight is not None else None

    goal_pct = 0
    if current_weight is not None and target_weight > 0:
        if current_weight == target_weight:
            goal_pct = 100
        elif current_weight > target_weight:
            goal_pct = max(5, min(100, round((target_weight / current_weight) * 100, 1)))
        else:
            goal_pct = max(5, min(100, round((current_weight / target_weight) * 100, 1)))

    chart_rows = list(reversed(history))
    chart_labels = [row['date'] for row in chart_rows]
    chart_weights = [row['weight'] for row in chart_rows]
    chart_bmis = [row['bmi'] for row in chart_rows]

    return render_template(
        'progress.html',
        active_page='progress',
        history=history,
        target_weight=target_weight,
        current_weight=current_weight,
        weight_diff=weight_diff,
        goal_pct=goal_pct,
        chart_labels=chart_labels,
        chart_weights=chart_weights,
        chart_bmis=chart_bmis
    )

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)