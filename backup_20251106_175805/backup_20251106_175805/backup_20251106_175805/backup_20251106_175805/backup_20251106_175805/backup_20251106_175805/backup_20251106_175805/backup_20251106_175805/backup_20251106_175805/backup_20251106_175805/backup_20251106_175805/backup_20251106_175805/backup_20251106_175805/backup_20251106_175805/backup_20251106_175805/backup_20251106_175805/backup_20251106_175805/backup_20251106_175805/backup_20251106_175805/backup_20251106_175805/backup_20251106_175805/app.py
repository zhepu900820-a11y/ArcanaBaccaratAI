# -*- coding: utf-8 -*-
import json
from flask import Flask, request, jsonify, render_template, session, redirect, url_for, flash
from db import init_db, get_user_by_username, create_user, verify_password, change_password, list_users

app = Flask(__name__)
app.secret_key = "arcana-dev-key"  # 之後可放到 .env

# 讀取設定
with open("config.json", "r", encoding="utf-8") as f:
    CFG = json.load(f)

# ====== 啟動時確保 DB 就緒 ======
with app.app_context():
    init_db()

# ====== AI 簡版（與第1段一致）======
def _recent_bp_prob(hist, N=12):
    last = [x for x in hist if x in ("B","P")][-N:]
    if not last: return 0.5, 0.5
    b = last.count("B"); p = last.count("P")
    s = max(b+p, 1)
    return b/s, p/s

def _streak_bias(hist):
    if len(hist) < 3: return 0.5, 0.5
    s = 1
    for i in range(len(hist)-2, -1, -1):
        if hist[i]==hist[i+1]:
            s+=1
        else:
            break
    last = hist[-1]
    if last == "B":
        return min(0.5+0.06*s, 0.8), 1-min(0.5+0.06*s, 0.8)
    if last == "P":
        return 1-min(0.5+0.06*s, 0.8), min(0.5+0.06*s, 0.8)
    return 0.5, 0.5

def _zigzag_bias(hist):
    seq = [x for x in hist if x in ("B","P")]
    if len(seq) < 6: return 0.5, 0.5
    ok = all(seq[-i] != seq[-i-1] for i in range(1,6))
    if not ok: return 0.5, 0.5
    return (0.55, 0.45) if seq[-1]=="P" else (0.45, 0.55)

def ai_predict(hist):
    N = CFG["ai"]["recent_N"]
    w_base = CFG["ai"]["base_weight"]
    w_streak = CFG["ai"]["streak_weight"]
    w_zigzag = CFG["ai"]["zigzag_weight"]

    pb, pp = _recent_bp_prob(hist, N)
    sb, sp = _streak_bias(hist)
    zb, zp = _zigzag_bias(hist)

    wb = w_base*pb + w_streak*sb + w_zigzag*zb
    wp = w_base*pp + w_streak*sp + w_zigzag*zp

    a=b=1.5
    wb = (wb*10 + a) / (10 + a + b)
    wp = (wp*10 + a) / (10 + a + b)

    choice = "B" if wb > wp else "P"
    conf = max(0.0, min(abs(wb-wp) + 0.5*max(wb,wp), 1.0))
    reason = f"近況/型態綜合傾向{'莊' if choice=='B' else '閒'}"
    return {"choice": choice, "confidence": round(conf,2), "reason": reason}

def settle_profit(bet_on, actual, units):
    if bet_on is None: return 0.0
    if actual == "T":
        return units*CFG["commission"]["tie"] if bet_on=="T" else 0.0
    if bet_on == actual:
        mult = CFG["commission"]["banker"] if bet_on=="B" else CFG["commission"]["player"]
        return units*mult
    return -1.0*units

# ====== 守門 ======
@app.before_request
def _guard():
    if request.path.startswith("/static"): return
    if request.path in {"/login", "/register"}: return
    if request.path in {"/api/status","/api/submit","/api/clear"} and session.get("user"): return
    if request.path in {"/", "/home", "/profile", "/admin"} and session.get("user"): return
    if request.path in {"/api/status","/api/submit","/api/clear"}: 
        return redirect(url_for("login"))
    if request.path in {"/", "/home", "/profile", "/admin"}:
        return redirect(url_for("login"))

# ====== 頁面 ======
@app.get("/")
def root():
    return redirect(url_for("home"))

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        u = (request.form.get("username") or "").strip()
        p = (request.form.get("password") or "").strip()
        if verify_password(u, p):
            row = get_user_by_username(u)
            session["user"] = {"username": u, "level": row["level"]}
            session.setdefault("history", [])
            session.setdefault("pnl", 0.0)
            session.setdefault("units", 1)
            return redirect(url_for("home"))
        return render_template("login.html", app_title="登入", error="帳號或密碼錯誤")
    return render_template("login.html", app_title="登入")

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        u = (request.form.get("username") or "").strip()
        p = (request.form.get("password") or "").strip()
        if not u or not p:
            return render_template("register.html", app_title="註冊", error="請填帳號與密碼")
        if get_user_by_username(u):
            return render_template("register.html", app_title="註冊", error="帳號已存在")
        try:
            create_user(u, p)
            flash("註冊成功，請登入使用。","success")
            return redirect(url_for("login"))
        except Exception as e:
            return render_template("register.html", app_title="註冊", error="註冊失敗")
    return render_template("register.html", app_title="註冊")

@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.get("/home")
def home():
    return render_template("index.html", app_title="Arcana Baccarat AI", user=session.get("user"))

@app.route("/profile", methods=["GET","POST"])
def profile():
    msg_ok, msg_err = None, None
    if request.method=="POST":
        old = (request.form.get("old_pass") or "")
        new = (request.form.get("new_pass") or "")
        u = session["user"]["username"]
        if not verify_password(u, old):
            msg_err = "原密碼錯誤"
        elif len(new)<4:
            msg_err = "新密碼至少 4 碼"
        else:
            change_password(u, new)
            msg_ok = "修改成功！"
    row = get_user_by_username(session["user"]["username"])
    return render_template("profile.html", app_title="個人/訂閱", user=session.get("user"),
                           level=row["level"], expire=row["expire_at"],
                           msg_ok=msg_ok, msg_err=msg_err)

@app.get("/admin")
def admin():
    users = list_users()
    return render_template("admin.html", app_title="後台管理", user=session.get("user"), users=users)

# ====== API ======
@app.get("/api/status")
def api_status():
    hist = session.get("history", [])
    s = {
        "b": hist.count("B"),
        "p": hist.count("P"),
        "t": hist.count("T"),
        "total": len(hist)
    }
    ai = ai_predict(hist)
    resp = {
        "ok": True,
        "user": session.get("user"),
        "stats": s,
        "route": [ {"B":"莊","P":"閒","T":"和"}[x] for x in hist[-40:] ],
        "suggestion": ai,
        "stake": {"name":"flat","step":1,"units":session.get("units",1)},
        "pnl": round(session.get("pnl",0.0),2)
    }
    return jsonify(resp)

@app.post("/api/submit")
def api_submit():
    data = request.get_json(silent=True) or {}
    txt = (data.get("text") or "").strip().upper()
    m = {"莊":"B","B":"B","閒":"P","閑":"P","P":"P","和":"T","T":"T"}
    side = m.get(txt)
    if not side:
        return jsonify(ok=False, msg="請輸入／按下：莊/閒/和（或 B/P/T）"), 400

    hist = session.get("history", [])
    hist.append(side)
    session["history"] = hist

    ai = ai_predict(hist)
    bet_on = ai["choice"]
    profit = settle_profit(bet_on, side, session.get("units",1))
    session["pnl"] = round(session.get("pnl",0.0) + profit, 2)

    s = {"b": hist.count("B"), "p": hist.count("P"), "t": hist.count("T"), "total": len(hist)}
    return jsonify(ok=True, stats=s,
                   route=[ {"B":"莊","P":"閒","T":"和"}[x] for x in hist[-40:] ],
                   suggestion=ai, stake={"name":"flat","step":1,"units":session.get("units",1)},
                   pnl=session["pnl"])

@app.post("/api/clear")
def api_clear():
    session["history"]=[]; session["pnl"]=0.0
    return jsonify(ok=True, stats={"b":0,"p":0,"t":0,"total":0}, route=[], suggestion=ai_predict([]), pnl=0.0)

if __name__=="__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
