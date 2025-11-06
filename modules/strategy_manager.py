# -*- coding: utf-8 -*-
def _cap_units(u, unit_max): return int(max(1, min(u, unit_max)))

def pick_strategy(confidence: float, last_result: str|None, lose_streak: int, cfg: dict):
    """根據信心/連輸切策略：高信心→進取（Paroli/1324），低信心或連輸→保守（flat/212），拉鋸時→martingale(輕量)。"""
    ct = cfg["ai"]["confidence_threshold"]
    if lose_streak >= cfg["risk"]["max_lose_streak"]:
        return "flat"
    if confidence >= ct + 0.12:
        return "paroli"
    if confidence >= ct:
        return "1324"
    if confidence >= ct - 0.08:
        return "212"
    return "flat"

def next_stake(session, confidence: float, cfg: dict):
    st = session.get("strategy_state", {"name":"flat","step":1,"win":0,"lose":0,"lose_streak":0})
    last_res = session.get("last_result")  # "win"/"lose"/None
    if last_res == "win":
        st["win"] = st.get("win",0)+1; st["lose"]=0
    elif last_res == "lose":
        st["lose"] = st.get("lose",0)+1; st["win"]=0
    st["lose_streak"] = st.get("lose",0)

    name = pick_strategy(confidence, last_res, st["lose_streak"], cfg)
    step = st.get("step",1)
    units = 1

    if name == "flat":
        units = 1; step = 1

    elif name == "1324":
        seq = [1,3,2,4]
        if last_res == "win": step = step + 1 if step < 4 else 1
        elif last_res == "lose": step = 1
        units = seq[(step-1) % 4]

    elif name == "212":
        seq = [2,1,2]
        if last_res == "win": step = step + 1 if step < 3 else 1
        elif last_res == "lose": step = 1
        units = seq[(step-1) % 3]

    elif name == "paroli":
        # 連贏加碼，輸回到1
        base = 1
        if last_res == "win": step = min(step+1, 3)
        elif last_res == "lose": step = 1
        units = base * step

    elif name == "martingale":
        # 輕量版（最多×4），贏則回1
        if last_res == "lose":
            step = min(step+1, 3)
        elif last_res == "win":
            step = 1
        units = 2 ** (step-1)

    # 可選：kelly-lite 以信心換算單位（保守版）
    if name == "kelly-lite":
        k = max(0.2, min(0.6, confidence))  # 0.2~0.6
        units = int(round(1 + 4*(k-0.2)/0.4))  # 1~5

    units = _cap_units(units, cfg["risk"]["unit_max"])

    st["name"] = name; st["step"] = step
    session["strategy_state"] = st
    return {"name": name, "step": step, "units": units, "lose_streak": st["lose_streak"]}
