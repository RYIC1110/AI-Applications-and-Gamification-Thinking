"""低碳通勤遊戲 - Python 後端
功能:
1. /api/evaluate  依 時間 / 費用 / 碳排 計算加分 (calculate_score)
2. /api/advise    選擇前:AI 顧問說明各方案差異 (不替玩家決定)
3. /api/feedback  選擇後:AI 顧問依結算結果給回饋
4. /api/health    檢查後端與本地 Ollama (gemma3:27b) 狀態

啟動前請先確認:  ollama pull gemma3:27b   且 Ollama 正在執行 (預設 http://localhost:11434)
執行:  python app.py   然後開啟 http://localhost:5000
"""
import os

import requests
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

RAW_OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "gemma3:27b").strip()
OLLAMA_TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT", "180"))  # 27B 首次載入較慢

app = Flask(__name__, static_folder=None)
CORS(app)

SCENARIO_LABEL = {
    "normal": "一般通勤日",
    "rain": "下雨天(步行與單車較慢)",
    "hurry": "趕時間(時限縮短)",
}


# ─────────────────────────── 計分 ───────────────────────────
def calculate_score(time_min, cost, carbon_g, limit_min, budget, baseline_g,
                    is_new_mode=False):
    breakdown = []
    on_time = time_min <= limit_min
    in_budget = cost <= budget

    if not (on_time and in_budget):
        reasons = []
        if not on_time:
            reasons.append(f"超過時限 {time_min - limit_min:.0f} 分鐘")
        if not in_budget:
            reasons.append(f"超出預算 {cost - budget:.0f} 元")
        return {"passed": False, "total": 0, "breakdown": [],
                "failReason": "、".join(reasons)}

    breakdown.append({"label": "準時且未超支", "points": 10,
                      "detail": f"{time_min:.0f}/{limit_min:.0f} 分、{cost:.0f}/{budget:.0f} 元"})

    if baseline_g > 0 and carbon_g < baseline_g:
        reduction = 1 - carbon_g / baseline_g
        pts = 5 + round(5 * reduction)
        breakdown.append({"label": "減碳分", "points": pts,
                          "detail": f"碳排 {carbon_g:.0f} g,比基準少 {reduction * 100:.0f}%"})

    slack = (limit_min - time_min) / limit_min if limit_min > 0 else 0
    pts = round(5 * min(1, slack / 0.5))
    if pts > 0:
        breakdown.append({"label": "效率分", "points": pts,
                          "detail": f"比時限提早 {limit_min - time_min:.0f} 分鐘"})

    saving = (budget - cost) / budget if budget > 0 else 0
    pts = round(5 * min(1, saving / 0.5))
    if pts > 0:
        breakdown.append({"label": "省錢分", "points": pts,
                          "detail": f"比預算省 {budget - cost:.0f} 元"})

    if (time_min <= 0.85 * limit_min and cost <= 0.85 * budget
            and carbon_g <= 0.7 * baseline_g):
        breakdown.append({"label": "平衡加成", "points": 3,
                          "detail": "時間、費用、碳排都落在最佳平衡區"})

    if is_new_mode:
        breakdown.append({"label": "探索分", "points": 5, "detail": "第一次嘗試這種運具組合"})

    return {"passed": True, "total": sum(b["points"] for b in breakdown),
            "breakdown": breakdown, "failReason": ""}


# ─────────────────────────── AI (Ollama) ───────────────────────────
SYSTEM_PROMPT = (
    "你是「低碳通勤」遊戲裡的 AI 路線顧問,對象是通勤的大學生。請用繁體中文、口吻親切。\n"
    "嚴格規則:\n"
    "1. 只能使用使用者提供的數字(時間、費用、碳排),不可自行編造票價、班次或路線。\n"
    "2. 碳排是示意估算,可用「約」「估算」等字眼。\n"
    "3. 這個遊戲沒有唯一標準答案,請說明取捨,不要強迫玩家選某一個方案。\n"
    "4. 全文 120~180 字,不要使用標題或條列符號。"
)


def num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def candidate_urls():
    urls = [RAW_OLLAMA_URL]
    if "localhost" in RAW_OLLAMA_URL:
        urls.append(RAW_OLLAMA_URL.replace("localhost", "127.0.0.1"))
    elif "127.0.0.1" in RAW_OLLAMA_URL:
        urls.append(RAW_OLLAMA_URL.replace("127.0.0.1", "localhost"))
    seen = []
    for u in urls:
        if u and u not in seen:
            seen.append(u)
    return seen


def resolve_ollama_connection():
    """找出可連線的 Ollama base URL 與安裝的模型名稱。"""
    last_err = None
    for base_url in candidate_urls():
        try:
            resp = requests.get(f"{base_url}/api/tags", timeout=5)
            resp.raise_for_status()
            models = [m.get("name", "") for m in (resp.json().get("models") or []) if m.get("name")]
            matched = pick_model_name(OLLAMA_MODEL, models)
            return {
                "reachable": True,
                "base_url": base_url,
                "installed_models": models,
                "resolved_model": matched,
                "model_installed": matched is not None,
                "error": None,
            }
        except Exception as exc:  # noqa: BLE001
            last_err = f"{base_url} -> {exc}"
    return {
        "reachable": False,
        "base_url": RAW_OLLAMA_URL,
        "installed_models": [],
        "resolved_model": None,
        "model_installed": False,
        "error": last_err or "無法連線至 Ollama",
    }


def pick_model_name(desired, installed_models):
    """比對目標模型名稱；若完全符合或前綴符合則回傳實際名稱。"""
    if not installed_models:
        return None
    desired_l = desired.lower()
    for name in installed_models:
        if name.lower() == desired_l:
            return name
    for name in installed_models:
        if name.lower().startswith(desired_l):
            return name
    base_prefix = desired_l.split(":")[0]
    for name in installed_models:
        if name.lower().startswith(base_prefix):
            return name
    return None


def delta_text(chosen, ref):
    dt = round(chosen["time"] - ref["time"])
    dc = round(ref["cost"] - chosen["cost"])
    dg = round(ref["carbon"] - chosen["carbon"])
    t = f"多花 {dt} 分鐘" if dt > 0 else (f"少花 {-dt} 分鐘" if dt < 0 else "時間相同")
    c = f"省 {dc} 元" if dc > 0 else (f"多花 {-dc} 元" if dc < 0 else "費用相同")
    g = f"少排 {dg} g CO₂e" if dg > 0 else (f"多排 {-dg} g CO₂e" if dg < 0 else "碳排相同")
    return f"相較「{ref['name']}」:{t}、{c}、{g}"


def build_facts(task, options, chosen_key=None, result=None):
    limit, budget = num(task.get("limit")), num(task.get("budget"))
    lines = [
        f"任務:從「{task.get('origin', '?')}」到「{task.get('destination', '?')}」,"
        f"距離約 {num(task.get('distanceKm')):.1f} 公里,限時 {limit:.0f} 分鐘,預算 {budget:.0f} 元,"
        f"情境:{SCENARIO_LABEL.get(task.get('scenario'), '一般通勤日')},"
        f"玩家可接受步行距離 {num(task.get('maxWalkKm')):.1f} 公里。",
        "各方案(由程式計算):",
    ]
    available = [o for o in options if o.get("available", True)]
    for o in options:
        if o.get("available", True):
            lines.append(f"- {o['name']}:{o['time']} 分鐘、{o['cost']} 元、碳排約 {o['carbon']} g CO₂e")
        else:
            lines.append(f"- {o['name']}:不可選({o.get('reason', '不符合條件')})")

    chosen = next((o for o in options if o.get("key") == chosen_key), None)
    if chosen:
        lines.append(f"玩家選擇:{chosen['name']}")
        fastest = min(available, key=lambda o: o["time"], default=None)
        greenest = min(available, key=lambda o: (o["carbon"], o["time"]), default=None)
        for ref, tag in ((fastest, "最快"), (greenest, "最低碳")):
            if ref and ref["key"] != chosen["key"]:
                lines.append(f"與{tag}方案比較:" + delta_text(chosen, ref))
        if result:
            if result.get("passed"):
                lines.append(f"結果:任務成功,獲得 {result.get('total')} 分。")
            else:
                lines.append(f"結果:任務失敗({result.get('failReason')}),可以重新選擇。")
    return "\n".join(lines)


def ask_ollama(user_prompt):
    """呼叫本地 Ollama。回傳 (text, active_model, error_msg)。"""
    conn = resolve_ollama_connection()
    if not conn["reachable"]:
        err = f"Ollama 未啟動或無法連線: {conn['error']}"
        print(f"[Ollama 錯誤] {err}", flush=True)
        return None, None, err

    model_to_use = conn["resolved_model"] or OLLAMA_MODEL
    if not conn["model_installed"]:
        print(
            f"[Ollama 提醒] 未直接找到 {OLLAMA_MODEL}，已安裝模型為 {conn['installed_models']}，嘗試使用 {model_to_use}",
            flush=True,
        )

    try:
        r = requests.post(
            f"{conn['base_url']}/api/chat",
            json={
                "model": model_to_use,
                "stream": False,
                "keep_alive": "30m",
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "options": {"temperature": 0.4, "num_predict": 400},
            },
            timeout=OLLAMA_TIMEOUT,
        )
        r.raise_for_status()
        payload = r.json()
        text = ((payload.get("message") or {}).get("content") or payload.get("response") or "").strip()
        if not text:
            return None, model_to_use, "Ollama 回傳空內容"
        return text, model_to_use, None
    except Exception as exc:  # noqa: BLE001
        err = f"{type(exc).__name__}: {exc}"
        print(f"[Ollama 呼叫失敗] model={model_to_use} -> {err}", flush=True)
        return None, model_to_use, err


def template_feedback(options, chosen_key, result, err_reason=None):
    suffix = f" ({err_reason})" if err_reason else " (範本回饋:Ollama 未連線)"
    chosen = next((o for o in options if o.get("key") == chosen_key), None)
    if not chosen:
        return f"請先比較各方案的時間、費用與碳排,再依今天的情境自己決定。{suffix}"
    ref = min((o for o in options if o.get("available", True)),
              key=lambda o: o["time"], default=None)
    cmp_text = delta_text(chosen, ref) + "。" if ref and ref["key"] != chosen["key"] else ""
    if result and result.get("passed"):
        return (f"你選了「{chosen['name']}」,{chosen['time']} 分鐘抵達、花 {chosen['cost']} 元,"
                f"碳排估算約 {chosen['carbon']} g CO₂e。{cmp_text}"
                f"這是在時間、費用與碳排之間的一種平衡,下次也可以試試別的組合。{suffix}")
    reason = (result or {}).get("failReason", "未達條件")
    return (f"這次「{chosen['name']}」沒有達成任務({reason})。{cmp_text}"
            f"可以重新選擇,看看哪個方案能同時顧到時限與預算。{suffix}")


def ai_reply(prompt, fallback, err_reason=None):
    text, active_model, err = ask_ollama(prompt)
    if text:
        return {"aiFeedback": text, "aiSource": f"ollama:{active_model}"}
    return {
        "aiFeedback": fallback(err or err_reason) if callable(fallback) else fallback,
        "aiSource": "template",
        "aiError": err or err_reason,
    }


# ─────────────────────────── 路由 ───────────────────────────
@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/api/health")
def health():
    conn = resolve_ollama_connection()
    return jsonify({
        "backend": True,
        "ollama": conn["reachable"],
        "ollamaUrl": conn["base_url"],
        "model": OLLAMA_MODEL,
        "resolvedModel": conn["resolved_model"],
        "modelInstalled": conn["model_installed"],
        "installedModels": conn["installed_models"],
        "error": conn["error"],
    })


@app.route("/api/evaluate", methods=["POST"])
def evaluate():
    data = request.get_json(silent=True) or {}
    task, chosen = data.get("task"), data.get("chosen")
    if not task or not chosen:
        return jsonify({"error": "無有效數據"}), 400

    result = calculate_score(
        time_min=num(chosen.get("time")),
        cost=num(chosen.get("cost")),
        carbon_g=num(chosen.get("carbon")),
        limit_min=num(task.get("limit")),
        budget=num(task.get("budget")),
        baseline_g=num(task.get("baselineCarbon")),
        is_new_mode=bool(data.get("isNewMode")),
    )
    return jsonify(result)


@app.route("/api/advise", methods=["POST"])
def advise():
    data = request.get_json(silent=True) or {}
    task, options = data.get("task"), data.get("options")
    if not task or not options:
        return jsonify({"error": "無有效數據"}), 400
    facts = build_facts(task, options)
    prompt = (f"{facts}\n\n玩家還沒選擇。請比較這些可選方案的取捨(例如哪個較快、哪個較省、哪個較低碳),"
              "說明不同情境下各自適合的理由,但不要替玩家做決定。")
    fallback = lambda err: f"各方案的時間、費用與碳排都列在卡片上,請依今天的限時與預算自己取捨。(範本回饋:{err or 'Ollama 未連線'})"
    return jsonify(ai_reply(prompt, fallback))


@app.route("/api/feedback", methods=["POST"])
def feedback():
    data = request.get_json(silent=True) or {}
    task, options = data.get("task"), data.get("options")
    key, result = data.get("chosenKey"), data.get("result")
    if not task or not options or not key:
        return jsonify({"error": "無有效數據"}), 400
    facts = build_facts(task, options, key, result)
    prompt = (f"{facts}\n\n請針對玩家這次的選擇給回饋:先一句總評,再說明這個選擇在時間、費用、碳排上的取捨,"
              "最後給一個「下次可以嘗試」的小建議(用建議口吻,不是唯一正確答案)。")
    fallback = lambda err: template_feedback(options, key, result, err)
    return jsonify(ai_reply(prompt, fallback))


if __name__ == "__main__":
    app.run(debug=True, port=5000)