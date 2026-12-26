"""Generate a network-free HTML audit report from local experiment outputs."""
import argparse
from html import escape
from pathlib import Path
from .data import bounded, decode
from .model import PROTOCOL, SOURCES


def percent(n):
    return "Undefined" if n is None else f"{100*n:.1f}%"


def dollars(cents):
    sign = "−" if cents < 0 else ""
    return f"{sign}${abs(cents)//100:,}.{abs(cents)%100:02d}"


def section(headers, rows):
    head = "".join(f'<th scope="col">{escape(h)}</th>' for h in headers)
    body = "".join("<tr>"+"".join("<td>"+escape(str(v))+"</td>" for v in row)+"</tr>" for row in rows)
    return '<div class="scroll"><table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>'


def render(result, paper=None):
    if result["schema"]!="qf-evaluation/1" or result["protocol"]!=PROTOCOL:
        raise ValueError("Unknown study")
    c = result["coverage"]
    source = c["source"]
    if source not in SOURCES:
        raise ValueError("Unknown source")
    fictional = source=="synthetic"
    mode = "Fictional markets" if fictional else "Historical observations"
    details = []
    for fold in result["folds"]:
        metrics = fold["models"]
        base = metrics["prior"]
        rows = []
        for key, name in (("prior","Prior frequency"),("logistic","Logistic regression"),("boosting","Gradient boosting")):
            m = metrics[key]
            rows.append([name, f'{m["brier"]:.5f}', f'{m["log_loss"]:.4f}', m["alerts"],
                         percent(m["precision"]), percent(m["recall"])])
        title = {"holdout":"Final holdout","walk-1":"First validation","walk-2":"Second validation"}[fold["name"]]
        summary = f'{base["positives"]} positive outcomes in {base["n"]} resolved forecasts'
        table = section(["Method","Brier","Log loss","Alerts","Precision","Recall"], rows)
        opened = " open" if fold["name"]=="holdout" else ""
        details.append(f'<details{opened}><summary>{title}</summary><p>{summary}. '
                       f'{fold["train"]:,} training rows · {fold["censored"]} unresolved or crossing a boundary.</p>{table}</details>')
    ledger = ""
    if paper is not None:
        if not fictional or paper["schema"]!="qf-synthetic-paper/1" or paper["synthetic"] is not True:
            raise ValueError("Paper results require a synthetic study")
        rows = []
        for k,name in [("no_trade","No trades"),("standard","Standard costs"),("stress","High costs")]:
            report = paper[k]
            if report["synthetic"] is not True or report["dataset"]!="QF-SYNTHETIC-ML":
                raise ValueError("Wrong ledger")
            closed = not any(int(p["units_atoms"]) or p["pending"] for p in report["positions"].values())
            fills = sum(int(r["filled_atoms"])>0 for r in report["journal"])
            cash, start = int(report["cash_minor"]),int(report["settings"]["initial_minor"])
            rows.append([name, fills, dollars(int(report["fees_minor"])), dollars(cash),
                         dollars(cash-start) if closed else "Unsettled"])
        ledger = '<h2>What did execution cost?</h2><p>Each portfolio starts with $1,000 in virtual cash. The Rust engine applies 0.25% fees and 0.25% slippage per fill in the standard run, rising to 1% each in the stress run.</p>'
        ledger += section(["Scenario","Fills","Fees","Cash","Net change"], rows)
        ledger += '<p>Slippage affects the execution price. The fee column shows direct charges only. These simulated markets have artificial depth.</p>'
    caveat = "This generated market has deliberately persistent trends. Its results cannot establish real returns." if fictional else "The sample is incomplete. Quoted outcomes do not establish executable liquidity or real returns."
    n = result["nonoverlap"]
    limits = " ".join(escape(s)+"." for s in result["limitations"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>QuantForge · {mode}</title><style>
:root{{color-scheme:dark;font:16px/1.6 system-ui,sans-serif;background:#0a0e16;color:#e8eef5}}
*{{box-sizing:border-box}} body{{margin:0 auto;padding:24px;max-width:980px}}
header{{display:flex;justify-content:space-between;align-items:center;font-size:1.15rem;border-bottom:1px solid #263142;padding-bottom:18px}}
b,summary{{color:#4aebcd}} header span{{font-size:.875rem;color:#c6d3e2}}
h1{{font-size:clamp(2rem,5vw,3.8rem);line-height:1.1;letter-spacing:-.05em;margin:40px 0 16px}}
h2{{margin:36px 0 8px;letter-spacing:-.03em}}p{{color:#a7b6c8;margin:10px 0 18px;max-width:780px}}
table{{width:100%;border-collapse:collapse;font-size:.925rem;font-variant-numeric:tabular-nums}}
th,td{{text-align:right;padding:12px 14px;white-space:nowrap;border-bottom:1px solid #273547}}th:first-child,td:first-child{{text-align:left}}
th{{font-size:.84rem;font-weight:550;color:#a7b6c8}}tr:last-child td{{border:none}}
.scroll{{overflow-x:auto;background:#111a28;border:1px solid #273547;border-radius:10px}}
summary{{font-weight:600;cursor:pointer;padding:12px 0}}details{{border-top:1px solid #263142;padding:4px 0}}
details[open]{{padding-bottom:18px}}details p{{margin-top:0}}footer{{color:#98aabd;font-size:.875rem;padding:16px 0;overflow-wrap:anywhere}}
@media(max-width:540px){{body{{padding:16px}}header{{align-items:start;gap:12px}}th,td{{padding:10px}}}}
</style></head>
<body><header><b>QuantForge</b><span>{mode} · Research only</span></header>
<main><h1>Can the model identify a 1% rise?</h1>
<p>Each forecast uses an hour of completed observations to estimate whether the price will be at least 1% higher 30 minutes later. {c["counts"].get("labeled",0):,} observations have complete labels across {c["labeled_series"]} series.</p>
<p>{caveat}</p>{ledger}
<h2>Forecast evaluation</h2><p>Each model uses earlier data only. Lower Brier scores and log loss are better. The alert threshold is 50%. Undefined values mean the metric had no valid denominator.</p>
{''.join(reversed(details))}
<p>Sampling one decision per series every 30 minutes leaves {n["count"]-n["unresolved"]} resolved holdout forecasts. Overlapping outcomes can exaggerate the amount of independent evidence.</p>
<h2>Limitations</h2><p>{limits}</p></main>
<footer>QuantForge · {escape(PROTOCOL)} · {escape(source)}<br>Input SHA-256 · {escape(c["digest"])}</footer></body></html>
"""


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evaluation", type=Path)
    parser.add_argument("--paper", type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    result=decode(bounded(args.evaluation, 16_000_000))
    paper=decode(bounded(args.paper, 8_000_000)) if args.paper else None
    content=render(result,paper)
    with args.out.open("x", encoding="utf-8") as file:
        file.write(content)
