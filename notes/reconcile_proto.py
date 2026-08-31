"""Prototype of the whole proposed tool. One function, one parameter."""
from collections import Counter

def reconcile(groups, txns, tolerance=0.01, population=None):
    """groups: [{key, lhs:[txn_id], rhs:[txn_id]}]  txns: {id: {value,...}}
    population: optional set of ids that COULD have been grouped, for coverage."""
    out, used = [], Counter()
    for g in groups:
        for side in ("lhs", "rhs"):
            dupes = [i for i, n in Counter(g[side]).items() if n > 1]
            if dupes:
                return {"error": f"{g['key']}: {side} lists {dupes} more than once"}
        l = sum(float(txns[i]["value"]) for i in g["lhs"])
        r = sum(float(txns[i]["value"]) for i in g["rhs"])
        d = round(l - r, 6)
        out.append({"key": g["key"], "lhs_sum": round(l, 2), "rhs_sum": round(r, 2),
                    "diff": d, "matched": abs(d) <= tolerance})
        used.update(g["lhs"] + g["rhs"])
    ok = sum(1 for o in out if o["matched"])
    res = {"reconciled": f"{ok}/{len(out)}",
           "residuals": [{"key": o["key"], "diff": o["diff"]} for o in out if not o["matched"]],
           "groups": out,
           "double_counted": [i for i, n in used.items() if n > 1]}
    if population is not None:
        missed = set(population) - set(used)
        res["coverage"] = f"grouped {len(set(used) & set(population))} of {len(population)}"
        res["unaccounted"] = sorted(missed)[:6]
    return res
