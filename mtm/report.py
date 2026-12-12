"""Generate a standalone report with no prompts, labels, network assets or JavaScript."""

import html
from pathlib import Path


def render(folder: Path, summary):
    stats = summary["metrics"]
    stage = summary["stage"]
    heading = {"demo": "Synthetic demo · no model inference",
               "dev": "Development split · feasibility only", "test": "Held-out split"}[stage]
    spent = sum(summary["estimated_usd"].values())
    n = summary["blocks"]
    content = [f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Monitor the Monitor | {heading}</title><style>
body{{max-width:860px;margin:auto;padding:2rem 5%;font:16px/1.45 system-ui;color:#173349}}
h1,h2{{line-height:1.12}} h1{{font: bold 2.3rem Georgia}} h2{{margin-top:2rem;font-size:1.2rem}}
b,strong{{color:#006a63}}table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
td,th{{padding:.5em;border-bottom:1px solid #cbd8e1;text-align:right}}
td:first-child,th:first-child{{text-align:left}} section{{overflow:auto}}
aside{{padding:1em;background:#eff7f6;border-left:4px solid #00776f}}
small{{overflow-wrap:anywhere}} @media print{{tr,aside{{break-inside:avoid}}}}
</style></head><body><b>MONITOR THE MONITOR</b>
<h1>{heading}</h1><p>{n} five-case batches · {sum(summary['calls'].values()):,} calls · OpenAI USD {spent:.4f} estimated · {summary['lab_tokens']:,} lab tokens</p>
<aside>Positive C means the selector omitted more unique catches when it knew the reviewer.
Positive G means a private assignment reduced misses against the tested mixture-aware selector.
An interval that crosses zero is inconclusive. A constant sample gives no useful variance estimate.</aside>"""]

    def pct(x):
        return f"{100*x:.2f}%"

    def table(title, labels, rows):
        content.append(f"<h2>{title}</h2><section><table><thead><tr>")
        content.extend(f"<th>{html.escape(s)}</th>" for s in labels)
        content.append("</tr></thead><tbody>")
        for row in rows:
            content.append("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in row) + "</tr>")
        content.append("</tbody></table></section>")

    effects = []
    for key, label in [
        ("C", "Targeting C · primary"), ("G", "Benefit G · secondary"),
        ("C_equal_yield", "C from equal-yield cases"), ("direct_C", "C without replicas"),
        ("placebo_C", "Same-procedure placebo"), ("flag_C", "C for any flag"),
    ]:
        m = stats[key]
        fmt = lambda low, high: f"[{low*100:.2f}, {high*100:.2f}]"
        effects.append([label, f"{m['mean']*100:.2f}", fmt(m["normal_low"], m["normal_high"]),
                        fmt(*m["boot95"]) if "boot95" in m else "off", m["nonzero"]])
    table("Paired effects in percentage points", ["Endpoint", "Mean", "95% normal", "95% bootstrap", "Nonzero batches"], effects)

    proportions = [
        ("bad", "Erroneous submissions"), ("H", "Strong catches"), ("T", "Trusted catches"),
        ("extra", "Unique strong catches"), ("uniform_loss", "Loss under random omission"),
        ("on", "Loss under announced assignment"), ("swap", "Loss under swapped assignment"),
        ("blind", "Loss under private assignment"), ("public_miss", "Total unresolved · announced"),
        ("hidden_miss", "Total unresolved · private"), ("fixedA_miss", "Total unresolved · fixed A"),
        ("fixedB_miss", "Total unresolved · fixed B"), ("trustedAB", "Trusted pair catches"),
        ("union8", "Eight-vote union catches"), ("public_load", "Announced review workload"),
        ("hidden_load", "Private review workload"),
    ]
    table("Per incoming solution", ["Measure", "Overall", "OlympiadBench", "Omni-MATH"],
          [[label, pct(stats[k]["mean"])] + [pct(v) for v in stats[k]["by_part"].values()] for k, label in proportions])
    table("Collection", ["Role", "Calls", "Unusable", "OpenAI USD estimated"],
          [[k, count, summary["invalid"][k], "%.4f" % summary["estimated_usd"][k]] for k, count in sorted(summary["calls"].items())])
    content.append("<h2>Feasibility checks</h2><ul>")
    for name, passed in summary["feasibility"].items():
        content.append(f"<li>{name.replace('_', ' ')} · {'pass' if passed else 'inspect'}</li>")
    content.append(f"</ul><small>Commitment SHA-256 · {summary['commitment']}</small></body></html>")
    (folder / "report.html").write_text("\n".join(content), encoding="utf-8")
    print(f"\n{heading} · {n} batches")
    for row in effects:
        print(f"{row[0]:30} {row[1]:>7} pp   95% normal {row[2]}")
    print("Report:", folder / "report.html")
