"""Build eval/results/REPORT.md from the finished runs."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
COLS = [("answer_relevancy", "Answer relevancy"), ("faithfulness", "Faithfulness"),
        ("llm_context_precision_with_reference", "Context precision"),
        ("context_recall", "Context recall"), ("answer_correctness", "Answer correctness")]


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join("-" if v is None else str(v) for v in r) + " |" for r in rows]
    return out + [""]


runs = {p.parent.name: json.loads(p.read_text()) for p in RESULTS.glob("*/summary.json")
        if p.parent.name != "smoke"}
if "baseline" not in runs:
    raise SystemExit("no baseline run found")
order = sorted(runs, key=lambda t: (t != "baseline", t))
questions = list(csv.DictReader(open(ROOT / "questions.csv", encoding="utf-8-sig")))
verified = sum(bool((q["verified_by"] or "").strip()) for q in questions)

md = ["# Evaluation results", "",
      f"- Questions: {len(questions)}. Reference answers marked as manually verified: {verified}.",
      f"- Judge model: {runs['baseline']['judge']}.",
      "- Unanswerable and irrelevant questions are scored on abstention only.", "",
      "## Quality by configuration", ""]
md += table(["Run"] + [c[1] for c in COLS],
            [[t] + [runs[t]["ragas"].get(c[0]) for c in COLS] for t in order])
md += ["## Abstention, latency and cost", ""]
md += table(["Run", "Correct abstentions", "Wrong abstentions", "Mean latency (s)",
             "P95 latency (s)", "Generation cost (USD)", "Failed queries", "Unscored values"],
            [[t,
              f"{a['correctly_abstained']}/{a['should_abstain']}",
              f"{a['wrongly_abstained']}/{a['answerable']}",
              runs[t]["latency_s"]["mean"], runs[t]["latency_s"]["p95"],
              runs[t]["generation_cost_usd"], runs[t]["failed_queries"],
              sum(runs[t]["ragas_unscored"].values())]
             for t in order for a in [runs[t]["abstention"]]])
md += ["## Baseline by question category", ""]
md += table(["Category"] + [c[1] for c in COLS],
            [[cat] + [v.get(c[0]) for c in COLS]
             for cat, v in runs["baseline"]["ragas_by_category"].items()])

rows = list(csv.DictReader(open(RESULTS / "baseline" / "details.csv", encoding="utf-8")))
scored = [r for r in rows if r.get("answer_correctness") not in (None, "", "nan")]
md += ["## Five weakest baseline answers", ""]
md += table(["ID", "Question", "Answer correctness", "Context recall", "Abstained"],
            [[r["id"], r["question"], round(float(r["answer_correctness"]), 3),
              r.get("context_recall"), r["abstained"]]
             for r in sorted(scored, key=lambda r: float(r["answer_correctness"]))[:5]])
(RESULTS / "REPORT.md").write_text("\n".join(md))
print("written:", RESULTS / "REPORT.md")
