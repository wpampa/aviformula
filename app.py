"""
AviFormula - Backend Flask con solver LP de mínimo costo
Tabla 3: 30 ingredientes reales con perfil aminoacídico completo
Tabla 1: Requerimientos por fase (ponedoras + parrilleros)
Unidades: precios en S/./kg | cantidades en kg/100kg de mezcla
"""
import json
from pathlib import Path
from flask import Flask, jsonify, request, send_file
import numpy as np
from scipy.optimize import linprog
import csv, io

app      = Flask(__name__)
DATA_DIR = Path(__file__).parent / "data"

def load_json(f): return json.load(open(DATA_DIR / f, encoding="utf-8"))
def get_requirements(): return load_json("requirements.json")["phases"]
def get_ingredients():  return load_json("ingredients.json")["ingredients"]

# ── Todos los nutrientes del modelo ───────────────────────────────────────────
NUTRIENTS = [
    ("proteina",     "Prot. %"),
    ("metcis",       "Met-Cis %"),
    ("calcio",       "Ca %"),
    ("fosforo_disp", "Fos-Dis %"),
    ("sodio",        "Sodio %"),
    ("ac_linoleico", "Ac.Lin. %"),
    ("fibra",        "Fibra %"),
    ("em_kcal",      "EM kcal/kg"),
    ("lisina",       "Lisina %"),
    ("triptofano",   "Tript. %"),
    ("treonina",     "Treon. %"),
    ("valina",       "Valina %"),
    ("leucina",      "Leucina %"),
    ("isoleucina",   "Isol. %"),
]
NUT_IDS    = [n[0] for n in NUTRIENTS]
NUT_LABELS = {n[0]: n[1] for n in NUTRIENTS}

# Umbral para considerar "usado"
USED_EPS = 0.0001

# ── Diagnóstico ───────────────────────────────────────────────────────────────
def diagnose(active, reqs):
    issues = []
    for nid, lbl in NUTRIENTS:
        req = reqs.get(nid)
        if not req: continue
        max_p = sum(i["nutrients"].get(nid,0)*(i["max_inclusion"]/100) for i in active)
        min_f = sum(i["nutrients"].get(nid,0)*(i["min_inclusion"]/100) for i in active)
        if req.get("min") and max_p < req["min"]:
            issues.append({"nutrient":nid,"label":lbl,"type":"deficit",
                "message":f"No se alcanza el mínimo de {req['min']} para {lbl} (máx posible: {round(max_p,4)})"})
        if req.get("max") and min_f > req["max"]:
            issues.append({"nutrient":nid,"label":lbl,"type":"excess",
                "message":f"Mínimos obligatorios superan el máximo de {req['max']} para {lbl}"})
    s_min = sum(i["min_inclusion"] for i in active)
    s_max = sum(i["max_inclusion"] for i in active)
    if s_min > 100: issues.append({"type":"sum","message":f"Suma de mínimos ({s_min:.1f}%) supera 100%"})
    if s_max < 100: issues.append({"type":"sum","message":f"Suma de máximos ({s_max:.1f}%) es menor que 100%"})
    sugg = set()
    for iss in issues:
        n = iss.get("nutrient","")
        if n=="calcio":       sugg.add("Agregar Caliza molida, Conchuela o Carbonato de calcio")
        elif n=="fosforo_disp": sugg.add("Agregar Fosfato dicálcico o Suplamin DIFOS")
        elif n=="em_kcal":    sugg.add("Agregar Aceite vegetal o más cereales energéticos")
        elif n=="proteina":   sugg.add("Agregar Torta de soya o Harina de pescado")
        elif n=="metcis":     sugg.add("Agregar DL-Metionina")
        elif n=="lisina":     sugg.add("Agregar L-Lisina HCl")
        elif n=="sodio":      sugg.add("Agregar Sal común")
    return issues, list(sugg)

# ── Solver LP ─────────────────────────────────────────────────────────────────
def optimize(active, reqs, prices_ov=None):
    n = len(active)
    if n == 0:
        return {"status":"error","message":"Sin ingredientes activos"}

    prices = [float(prices_ov[i["id"]]) if prices_ov and i["id"] in prices_ov
              else i["default_price"] for i in active]
    c = np.array(prices, float)

    # Sólo usar nutrientes que tienen requerimiento en esta fase
    active_nuts = [nid for nid in NUT_IDS if nid in reqs]

    A = np.zeros((len(active_nuts), n))
    for j, ing in enumerate(active):
        for i, nid in enumerate(active_nuts):
            A[i][j] = ing["nutrients"].get(nid, 0) / 100.0

    rows_ub, rhs_ub = [], []
    for i, nid in enumerate(active_nuts):
        req = reqs[nid]
        if req.get("min") is not None:
            rows_ub.append(-A[i]); rhs_ub.append(-req["min"])
        if req.get("max") is not None:
            rows_ub.append( A[i]); rhs_ub.append( req["max"])

    bounds   = [(i["min_inclusion"], i["max_inclusion"]) for i in active]
    A_ub_arr = np.array(rows_ub) if rows_ub else None
    b_ub_arr = np.array(rhs_ub)  if rhs_ub  else None

    res = linprog(
        c,
        A_ub=A_ub_arr, b_ub=b_ub_arr,
        A_eq=np.array([np.ones(n)]), b_eq=np.array([100.0]),
        bounds=bounds,
        method="highs"
    )

    if res.status == 0:
        x = res.x
        cost_100kg = float(sum(x[j]*prices[j] for j in range(n)))

        # Calcular todos los nutrientes
        diet_all = {}
        for nid in NUT_IDS:
            val = sum(active[j]["nutrients"].get(nid,0)/100.0 * x[j] for j in range(n))
            diet_all[nid] = round(val, 4)

        # ✅ Recipe: incluir todos los seleccionados, con marca used + clase para UI
        recipe = []
        used_count = 0
        for j, ing in enumerate(active):
            used = float(x[j]) > USED_EPS
            if used:
                used_count += 1

            contrib = {nid: round(ing["nutrients"].get(nid,0)/100.0*float(x[j]), 4) for nid in NUT_IDS}
            recipe.append({
                "id":            ing["id"],
                "name":          ing["name"],
                "category":      ing["category"],
                "inclusion_pct": round(float(x[j]), 3),
                "kg_por_100kg":  round(float(x[j]), 3),
                "price_kg":      round(float(prices[j]), 2),
                "cost_contrib":  round(float(x[j]*prices[j]), 3),
                "nutrients":     contrib,
                "used":          bool(used),
                # etiquetas para UI (coloreo / estilo)
                "row_tag":       "in" if used else "out",
                "row_class":     "row-in" if used else "row-out",
            })

        selected_count = len(active)
        unused_count = selected_count - used_count

        # ✅ Orden: primero los usados, luego los no usados (al final)
        recipe.sort(key=lambda r: (not r["used"], r["name"].lower()))

        balance = {}
        for nid in NUT_IDS:
            req  = reqs.get(nid, {})
            val  = diet_all[nid]
            rmin = req.get("min")
            rmax = req.get("max")
            st   = "ok"
            if rmin is not None and val < rmin*0.9999:
                st = "deficit"
            elif rmax is not None and val > rmax*1.0001:
                st = "excess"
            balance[nid] = {
                "value":    val,
                "req_min":  rmin, "req_max": rmax,
                "status":   st,
                "diff_min": round(val-rmin,4) if rmin is not None else None,
                "diff_max": round(rmax-val,4) if rmax is not None else None,
                "label":    NUT_LABELS.get(nid, nid),
                "unit":     req.get("unit","")
            }

        alerts = []
        for nid, b in balance.items():
            if b["status"] == "deficit" and b["diff_min"] is not None:
                alerts.append(f"⚠ {b['label']}: falta {abs(b['diff_min']):.4f} {b['unit']}")
            elif b["status"] == "excess" and b["diff_max"] is not None:
                alerts.append(f"⚠ {b['label']}: exceso {abs(b['diff_max']):.4f} {b['unit']}")

        return {
            "status": "optimal",
            "overall": "CUMPLE" if not alerts else "NO CUMPLE",
            "cost_100kg": round(cost_100kg, 2),
            "recipe": recipe,
            "nutrient_balance": balance,
            "alerts": alerts,
            "nut_ids": NUT_IDS,
            "nut_labels": NUT_LABELS,
            # ✅ nuevos contadores
            "selected_count": selected_count,
            "used_count": used_count,
            "unused_count": unused_count,
        }

    elif res.status == 2:
        issues, sugg = diagnose(active, reqs)
        return {
            "status":"infeasible",
            "message":"No existe solución con los ingredientes disponibles.",
            "issues":issues,
            "suggestions":sugg
        }
    else:
        return {"status":"error","message":f"Error del solver: {res.message}"}

# ── API ───────────────────────────────────────────────────────────────────────
@app.route("/api/phases")
def api_phases():
    p = get_requirements()
    return jsonify({k:{"label":v["label"],"species":v["species"]} for k,v in p.items()})

@app.route("/api/ingredients")
def api_ingredients():
    return jsonify(get_ingredients())

@app.route("/api/requirements/<phase_id>")
def api_requirements(phase_id):
    p = get_requirements()
    if phase_id not in p:
        return jsonify({"error":"Fase no encontrada"}),404
    return jsonify(p[phase_id])

@app.route("/api/optimize", methods=["POST"])
def api_optimize():
    body = request.get_json()
    if not body:
        return jsonify({"error":"Body JSON requerido"}),400

    phase_id   = body.get("phase_id")
    avail_ids  = set(body.get("available_ids",[]))
    prices_ov  = body.get("prices",{})
    inc_ov     = body.get("inclusions",{})

    if not phase_id:
        return jsonify({"error":"phase_id requerido"}),400

    phases = get_requirements()
    if phase_id not in phases:
        return jsonify({"error":f"Fase '{phase_id}' no encontrada"}),404

    reqs = phases[phase_id]["nutrients"]

    active = []
    for ing in get_ingredients():
        if ing["id"] in avail_ids:
            ic = dict(ing)
            if ing["id"] in inc_ov:
                ov = inc_ov[ing["id"]]
                if "min" in ov: ic["min_inclusion"]=float(ov["min"])
                if "max" in ov: ic["max_inclusion"]=float(ov["max"])
            active.append(ic)

    if not active:
        return jsonify({"status":"error","message":"Sin ingredientes"}),400

    result = optimize(active, reqs, prices_ov)
    result["phase_id"]    = phase_id
    result["phase_label"] = phases[phase_id]["label"]
    return jsonify(result)

@app.route("/api/export/csv", methods=["POST"])
def export_csv():
    body   = request.get_json()
    result = body.get("result",{})
    out    = io.StringIO()
    w      = csv.writer(out)
    cost   = result.get("cost_100kg",0)
    nids   = NUT_IDS
    nlbls  = NUT_LABELS

    w.writerow(["RECETA BALANCEADA - AviFormula"])
    w.writerow(["Fase:", result.get("phase_label","")])
    w.writerow(["Costo por 100 kg de mezcla:", f"S/. {cost:.2f}"])
    w.writerow([])
    w.writerow(["Alimento","Categoría","Mezcla %","kg/100kg","S/./kg","Costo S/."]
               + [nlbls.get(n,n) for n in nids])

    for r in result.get("recipe",[]):
        w.writerow([r["name"],r["category"],
                    f"{r['inclusion_pct']:.3f}", f"{r['kg_por_100kg']:.3f}",
                    f"{r['price_kg']:.2f}", f"{r['cost_contrib']:.3f}"]
                   + [f"{r['nutrients'].get(n,0):.4f}" for n in nids])

    bal = result.get("nutrient_balance",{})
    w.writerow(["Total","","100.000","100.000","",f"{cost:.2f}"]
               + [f"{bal.get(n,{}).get('value',0):.4f}" for n in nids])
    w.writerow([])
    w.writerow(["Requerimiento Mín","","","","",""]
               + [str(bal.get(n,{}).get("req_min","")) for n in nids])
    w.writerow(["Requerimiento Máx","","","","",""]
               + [str(bal.get(n,{}).get("req_max","")) for n in nids])
    w.writerow(["Diferencia","","","","",""]
               + [str(bal.get(n,{}).get("diff_min","")) for n in nids])

    return send_file(io.BytesIO(out.getvalue().encode("utf-8-sig")),
                     mimetype="text/csv", as_attachment=True,
                     download_name="receta_aviformula.csv")

@app.route("/")
def index():
    return open(Path(__file__).parent/"templates"/"index.html", encoding="utf-8").read()

import os

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=False, host="0.0.0.0", port=port)