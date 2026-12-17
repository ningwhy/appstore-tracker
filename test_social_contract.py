"""社媒证据新鲜度契约单测：正常 + 破坏验证。

用法：python3 test_social_contract.py --dir /www/wwwroot/opening
"""
import argparse, copy, json, os, sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import opportunity_contract as C

ap = argparse.ArgumentParser()
ap.add_argument("--dir", default="/www/wwwroot/opening")
args = ap.parse_args()
p = json.load(open(os.path.join(args.dir, "social_breakout_data.json"), encoding="utf-8"))


def run(payload, label, want_ok):
    try:
        C.assert_social_breakout(payload, where="test")
        ok, msg = True, ""
    except C.ContractViolation as e:
        ok, msg = False, str(e)
    if ok == want_ok:
        print("PASS %-28s -> %s" % (label, "PASS" if ok else "FAIL: " + msg[:90]))
    else:
        print("FAIL %-28s -> 期望%s 实际%s" % (label, want_ok, ok))
        sys.exit(1)


run(p, "线上产物（陈旧但已标注）", True)

x = copy.deepcopy(p); x["meta"].pop("evidenceMeta")
run(x, "删 evidenceMeta", False)
x = copy.deepcopy(p); x["meta"]["evidenceMeta"]["stale"] = False
run(x, "陈旧却标新鲜", False)
x = copy.deepcopy(p); x["meta"]["evidence_count"] = 4
run(x, "用文件条数冒充命中", False)
x = copy.deepcopy(p); x["meta"]["evidenceMeta"]["matched"] += 1
run(x, "命中数错", False)
x = copy.deepcopy(p); x["meta"]["evidenceMeta"]["max_age_days"] = 99
run(x, "阈值漂移", False)

# 构造「陈旧证据仍标 verified」的假产物
x = copy.deepcopy(p)
aid = next((c["id"] for c in (p.get("game") or []) + (p.get("nongame") or [])), None)
if aid:
    rows = (x["game"] or []) + (x["nongame"] or [])
    fake = {"verified": True, "mechanism": "测试", "_stale": True, "staleDays": 27}
    for c in rows:
        if c["id"] == aid:
            c["social"] = fake
            break
    x["meta"]["evidenceMeta"]["matched"] += 1
    run(x, "陈旧证据标已取证", False)
print("全部破坏验证完成")
