"""新冒头轨契约单测：正常 + 7 项破坏验证。

用法：python3 test_newly_contract.py --dir /www/wwwroot/opening
（目录需含 true_opportunity_data.json；这是日更产物，不入库）
"""
import argparse, copy, json, os, sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import opportunity_contract as C

ap = argparse.ArgumentParser()
ap.add_argument("--dir", default="/www/wwwroot/opening",
                help="含 true_opportunity_data.json 的目录")
args = ap.parse_args()

p = json.load(open(os.path.join(args.dir, "true_opportunity_data.json"),
                   encoding="utf-8"))
B, PER = C.NEWLY_FRESH_DAYS, C.NEWLY_BONUS_PER_DAY


def build(payload):
    newly = {"fresh_days": B, "bonus_per_day": PER}
    for key in ("game", "nongame"):
        rows = []
        for c in payload["early_" + key]:
            fd = c.get("firstAgeDays")
            if not isinstance(fd, int) or not (0 <= fd <= B):
                continue
            d = dict(c)
            d["earlyId"] = c["id"]
            bonus = round(max(0, B - fd) * PER, 1)
            base = c["scoreEarly"]["total"]
            d["scoreNewly"] = {"base": base, "freshBonus": bonus,
                               "total": round(base + bonus, 1), "note": "test"}
            rows.append(d)
        rows.sort(key=lambda c: (-c["scoreNewly"]["total"], -c["scoreNewly"]["base"]))
        payload["newly_" + key] = rows
        newly["count_" + key] = len(rows)
    newly["count"] = newly["count_game"] + newly["count_nongame"]
    payload["meta"]["early"]["newly"] = newly
    return payload


def run(payload, label, want_ok):
    try:
        C.assert_true_opportunity(payload, where="test")
        ok = True
        msg = ""
    except C.ContractViolation as e:
        ok, msg = False, str(e)
    if ok == want_ok:
        print("PASS %-28s -> %s" % (label, "PASS" if ok else "FAIL: " + msg[:90]))
    else:
        print("FAIL %-28s -> 期望%s 实际%s" % (label, want_ok, ok))
        sys.exit(1)


good = build(copy.deepcopy(p))
run(good, "正常数据", True)
print("  newly counts:", good["meta"]["early"]["newly"])

x = copy.deepcopy(good); del x["newly_game"]; x["meta"]["early"].pop("newly")
run(x, "删 newly 字段", False)
x = copy.deepcopy(good); bad = dict(x["early_game"][0]); bad["id"] = "BAD"; bad["earlyId"] = "BAD"
bad["firstAgeDays"] = 30; bad["scoreNewly"] = {"base": 50, "freshBonus": 0, "total": 50}
x["newly_game"].insert(0, bad); x["meta"]["early"]["newly"]["count_game"] += 1
run(x, "老品混入新轨", False)
x = copy.deepcopy(good); x["meta"]["early"]["newly"]["bonus_per_day"] = 9.9
run(x, "加成常量漂移", False)
x = copy.deepcopy(good); x["newly_game"][0]["scoreNewly"]["total"] += 10
run(x, "分数算错", False)
x = copy.deepcopy(good); x["meta"]["early"]["newly"]["count_game"] += 1
run(x, "计数错", False)
x = copy.deepcopy(good); x["newly_game"].reverse()
run(x, "排序打乱", False)
x = copy.deepcopy(good); x["newly_game"][0]["id"] = "OUTSIDER"
x["newly_game"][0]["earlyId"] = "OUTSIDER"
run(x, "越出 early 池", False)
print("全部破坏验证完成")
