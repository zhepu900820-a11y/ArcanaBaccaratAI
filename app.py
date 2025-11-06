# -*- coding: utf-8 -*-
import json
from flask import Flask, request, jsonify, render_template, session, redirect, url_for, flash
from db import init_db, get_user_by_username, create_user, verify_password, change_password, list_users, set_subscription
from modules.strategy_manager import next_stake

app = Flask(__name__)
app.secret_key = "arcana-dev-key"

with open("config.json","r",encoding="utf-8") as f:
    CFG = json.load(f)

with app.app_context():
    init_db()

# ====== AI（同前一段，略調參）======
def _recent_bp_prob(hist, N=20):
    last = [x for x in hist if x in ("B","P")][-N:]
    if not last: return 0.5, 0.5
    b = last.count("B"); p = last.count("P"); s=max(b+p,1)
    return b/s, p/s

def _streak_bias(hist):
    if len(hist)<3: return 0.5,0.5
    s=1
    for i in range(len(hist)-2,-1,-1):
        if hist[i]==hist[i+1]: s+=1
        else: break
    last=hist[-1]
    if last=="B":
        v=min(0.5+0.06*s,0.8); return v,1-v
    if last=="P":
        v=min(0.5+0.06*s,0.8); return 1-v,v
    return 0.5,0.5

def _zigzag_bias(hist):
    seq=[x for x in hist if x in ("B","P")]
    if len(seq)<6: return 0.5,0.5
    ok=all(seq[-i]!=seq[-i-1] for i in range(1,6))
    return (0.55,0.45) if ok and seq[-1]=="P" else ((0.45,0.55) if ok else (0.5,0.5))

def ai_predict(hist):
    a=CFG["ai"]; pb,pp=_recent_bp_prob(hist,a["recent_N"])
    sb,sp=_streak_bias(hist); zb,zp=_zigzag_bias(hist)
    wb=a["base_weight"]*pb + a["streak_weight"]*sb + a["zigzag_weight"]*zb
    wp=a["base_weight"]*pp + a["streak_weight"]*sp + a["zigzag_weight"]*zp
    alpha=1.5; beta=1.5
    wb=(wb*10+alpha)/(10+alpha+beta); wp=(wp*10+alpha)/(10+alpha+beta)
    choice="B" if wb>wp else "P"
    conf=max(0.0,min(abs(wb-wp)+0.5*max(wb,wp),1.0))
    return {"choice":choice,"confidence":round(conf,2),"reason":f"綜合近況/型態傾向{'莊' if choice=='B' else '閒'}"}

def settle_profit(bet_on, actual, units):
    if bet_on is None: return 0.0
    if actual=="T":
        return units*CFG["commission"]["tie"] if bet_on=="T" else 0.0
    if bet_on==actual:
        mult=CFG["commission"]["banker"] if bet_on=="B" else CFG["commission"]["player"]
        return units*mult
    return -1.0*units

# ====== 守門 ======
@app.before_request
def _guard():
    if request.path.startswith("/static"): return
    if request.path in {"/login","/register"}: return
    if request.path in {"/api/status","/api/submit","/api/undo","/api/clear"} and session.get("user"): return
    if request.path in {"/","/home","/profile","/admin","/subscribe"} and session.get("user"): return
    if request.path in {"/api/status","/api/submit","/api/undo","/api/clear"}:
        return redirect(url_for("login"))
    if request.path in {"/","/home","/profile","/admin","/subscribe"}:
        return redirect(url_for("login"))

# ====== 頁面 ======
@app.get("/")
def root(): return redirect(url_for("home"))

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        u=(request.form.get("username") or "").strip()
        p=(request.form.get("password") or "").strip()
        if verify_password(u,p):
            row=get_user_by_username(u)
            session["user"]={"username":u,"level":row["level"],"expire":row["expire_at"]}
            session.setdefault("history",[]); session.setdefault("pnl",0.0)
            session.setdefault("units",1); session.setdefault("last_result",None)
            session.setdefault("stack",[])  # for undo
            session.setdefault("strategy_state",{"name":"flat","step":1,"lose_streak":0})
            return redirect(url_for("home"))
        return render_template("login.html", app_title="登入", error="帳號或密碼錯誤")
    return render_template("login.html", app_title="登入")

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        u=(request.form.get("username") or "").strip()
        p=(request.form.get("password") or "").strip()
        if not u or not p:
            return render_template("register.html", app_title="註冊", error="請填帳號與密碼")
        if get_user_by_username(u):
            return render_template("register.html", app_title="註冊", error="帳號已存在")
        create_user(u,p); flash("註冊成功，請登入使用。","success")
        return redirect(url_for("login"))
    return render_template("register.html", app_title="註冊")

@app.get("/logout")
def logout(): session.clear(); return redirect(url_for("login"))

@app.get("/home")
def home(): return render_template("index.html", app_title="Arcana Baccarat AI", user=session.get("user"))

@app.route("/profile", methods=["GET","POST"])
def profile():
    msg_ok=msg_err=None
    if request.method=="POST":
        old=(request.form.get("old_pass") or "")
        new=(request.form.get("new_pass") or "")
        u=session["user"]["username"]
        if not verify_password(u,old): msg_err="原密碼錯誤"
        elif len(new)<4: msg_err="新密碼至少 4 碼"
        else: change_password(u,new); msg_ok="修改成功！"
    row=get_user_by_username(session["user"]["username"])
    session["user"]["level"]=row["level"]; session["user"]["expire"]=row["expire_at"]
    return render_template("profile.html", app_title="個人/訂閱",
                           user=session.get("user"), level=row["level"], expire=row["expire_at"],
                           msg_ok=msg_ok, msg_err=msg_err)

@app.get("/admin")
def admin(): return render_template("admin.html", app_title="後台管理", user=session.get("user"), users=list_users())

@app.get("/subscribe")
def subscribe(): return render_template("subscribe.html", app_title="訂閱方案", user=session.get("user"))

# 模擬金流（選方案→直接升級）
@app.post("/api/mock_checkout")
def api_mock_checkout():
    data = request.get_json(silent=True) or {}
    plan = (data.get("plan") or "monthly").lower()  # monthly/quarterly/yearly
    months = 1 if plan=="monthly" else (3 if plan=="quarterly" else 12)
    level = "vip"  # 統一升級成VIP
    u = session["user"]["username"]
    set_subscription(u, level, months)
    row = get_user_by_username(u)
    session["user"]["level"]=row["level"]; session["user"]["expire"]=row["expire_at"]
    return jsonify(ok=True, msg="訂閱成功", level=row["level"], expire=row["expire_at"])

# ====== API（狀態、提交、撤銷、清空）======
@app.get("/api/status")
def api_status():
    hist=session.get("history",[])
    s={"b":hist.count("B"),"p":hist.count("P"),"t":hist.count("T"),"total":len(hist)}
    ai=ai_predict(hist)
    stake=next_stake(session, ai["confidence"], CFG)
    return jsonify(ok=True,user=session.get("user"),stats=s,
                   route=[{"B":"莊","P":"閒","T":"和"}[x] for x in hist[-40:]],
                   suggestion=ai, stake=stake, pnl=round(session.get("pnl",0.0),2))

@app.post("/api/submit")
def api_submit():
    data=request.get_json(silent=True) or {}
    txt=(data.get("text") or "").strip().upper()
    m={"莊":"B","B":"B","閒":"P","閑":"P","P":"P","和":"T","T":"T"}
    side=m.get(txt)
    if not side: return jsonify(ok=False,msg="請輸入／按：莊/閒/和（或 B/P/T）"),400

    hist=session.get("history",[])
    hist.append(side); session["history"]=hist

    ai=ai_predict(hist)
    stake=next_stake(session, ai["confidence"], CFG)
    bet_on=ai["choice"]
    profit=settle_profit(bet_on, side, stake["units"])
    session["pnl"]=round(session.get("pnl",0.0)+profit,2)
    session["last_result"]="win" if profit>0 else ("tie" if profit==0 else "lose")

    # push stack for undo
    stack=session.get("stack",[])
    stack.append({"side":side,"bet_on":bet_on,"units":stake["units"],"profit":profit})
    session["stack"]=stack

    s={"b":hist.count("B"),"p":hist.count("P"),"t":hist.count("T"),"total":len(hist)}
    return jsonify(ok=True,stats=s,
                   route=[{"B":"莊","P":"閒","T":"和"}[x] for x in hist[-40:]],
                   suggestion=ai, stake=stake, pnl=session["pnl"])

@app.post("/api/undo")
def api_undo():
    hist=session.get("history",[])
    stack=session.get("stack",[])
    if not hist or not stack: return jsonify(ok=False,msg="無可撤銷"),400
    hist.pop(); session["history"]=hist
    last=stack.pop(); session["stack"]=stack
    session["pnl"]=round(session.get("pnl",0.0)-last["profit"],2)
    session["last_result"]=None
    ai=ai_predict(hist); stake=next_stake(session, ai["confidence"], CFG)
    s={"b":hist.count("B"),"p":hist.count("P"),"t":hist.count("T"),"total":len(hist)}
    return jsonify(ok=True,stats=s,
                   route=[{"B":"莊","P":"閒","T":"和"}[x] for x in hist[-40:]],
                   suggestion=ai, stake=stake, pnl=session["pnl"])

@app.post("/api/clear")
def api_clear():
    session["history"]=[]; session["pnl"]=0.0; session["last_result"]=None
    session["stack"]=[]; session["strategy_state"]={"name":"flat","step":1,"lose_streak":0}
    return jsonify(ok=True,stats={"b":0,"p":0,"t":0,"total":0},route=[],suggestion=ai_predict([]),pnl=0.0)

if __name__=="__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
