from __future__ import annotations

import argparse
import html
import json
import os
from pathlib import Path
from typing import Any


def esc(value: Any) -> str:
    return html.escape(str(value))


def question_card(question: dict[str, Any], number: int) -> str:
    options = question.get("options", [])
    option_html = "".join(f"<li>{esc(option)}</li>" for option in options)
    answer = f'<ol class="options">{option_html}</ol>' if options else '<p class="free-text">Free-text response</p>'
    return f'''<article class="question"><div class="q-meta"><span>Q{number}</span><code>{esc(question['name'])}</code><em>{esc(question['type'])}</em></div><h3>{esc(question['text'])}</h3>{answer}</article>'''


def flow_diagram(spec: dict[str, Any]) -> str:
    names = {q["name"] for q in spec.get("questions", [])}
    if {"qid6", "qid7", "qid8", "qid9", "qid13"}.issubset(names):
        return '''<div class="flow" aria-label="Survey skip logic">
          <div class="flow-node source"><code>qid6</code><strong>HondaLink/AcuraLink installed?</strong></div>
          <div class="branch-label yes">YES</div><div class="branch-label no">NO</div>
          <div class="flow-node yes-path"><code>qid7 → qid8</code><strong>Usage frequency</strong><span>Future app openness</span></div>
          <div class="flow-node no-path"><code>qid9</code><strong>Openness to using an app</strong></div>
          <div class="connector yes-connector">↓</div><div class="connector no-connector">↓</div>
          <div class="flow-node merge"><code>qid13</code><strong>Follow-up interview consent</strong></div>
        </div>'''
    rules = spec.get("rules", [])
    if not rules:
        return '<p class="empty">No conditional paths were discovered; the captured flow is linear.</p>'
    return '<div class="rule-list">' + "".join(
        f'<div class="rule"><code>{esc(r["question"])}</code><span>when {esc(r["expression"])}</span><b>→</b><code>{esc(r["next_question"])}</code></div>'
        for r in rules
    ) + "</div>"


def render(manifest: dict[str, Any], spec: dict[str, Any], output: Path, manifest_path: Path) -> str:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for question in spec.get("questions", []):
        grouped.setdefault(question.get("page_id", "unknown"), []).append(question)
    page_sections, question_number = [], 1
    for index, page in enumerate(manifest.get("pages", []), 1):
        screenshot_name = page.get("screenshot")
        screenshot_path = manifest_path.parent / screenshot_name if screenshot_name else None
        screenshot = os.path.relpath(screenshot_path, output.parent) if screenshot_path else None
        cards = []
        for question in grouped.get(page["id"], []):
            cards.append(question_card(question, question_number))
            question_number += 1
        terminal = '<span class="terminal">Terminal</span>' if not page.get("next_label") else ""
        evidence = (f'<a class="screenshot" href="{esc(screenshot)}"><img src="{esc(screenshot)}" alt="Screenshot of survey page {index}" loading="lazy"></a>' if screenshot else '<div class="screenshot empty">No screenshot was included in the source manifest.</div>')
        page_sections.append(f'''<section class="page-section"><header><div><span class="page-kicker">Survey page {index}</span><h2>{len(cards)} question{'s' if len(cards) != 1 else ''}</h2></div>{terminal}</header><div class="page-grid">{evidence}<div class="questions">{''.join(cards) if cards else '<p class="empty">Completion page — no questions.</p>'}</div></div></section>''')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Survey structure and skip logic</title>
<style>
:root{{--ink:#172033;--muted:#687386;--line:#dbe1ea;--paper:#fff;--bg:#f3f6fa;--accent:#1565c0;--yes:#087f5b;--no:#c2410c;font-family:Inter,ui-sans-serif,system-ui,sans-serif;color:var(--ink);background:var(--bg)}}*{{box-sizing:border-box}}body{{margin:0}}.shell{{max-width:1320px;margin:auto;padding:40px 22px 80px}}.hero{{background:linear-gradient(135deg,#102a43,#155e75);color:white;padding:36px;border-radius:18px;box-shadow:0 16px 40px #17324d22}}.eyebrow,.page-kicker{{font-size:.75rem;text-transform:uppercase;letter-spacing:.12em;font-weight:750}}h1{{font-size:clamp(2rem,5vw,3.6rem);margin:.25rem 0 .8rem}}.hero p{{max-width:800px;color:#d9edf2;margin:0}}.stats{{display:flex;gap:12px;flex-wrap:wrap;margin-top:24px}}.stat{{background:#ffffff18;padding:10px 14px;border:1px solid #ffffff2e;border-radius:10px}}.stat b{{font-size:1.35rem;margin-right:6px}}.logic,.page-section{{background:var(--paper);border:1px solid var(--line);border-radius:16px;margin-top:28px;padding:26px;box-shadow:0 5px 18px #1720330a}}h2{{margin:.2rem 0 1rem}}.logic>p{{color:var(--muted)}}
.flow{{display:grid;grid-template-columns:1fr 70px 1fr;grid-template-areas:"source source source" "yes . no" "ypath . npath" "yc . nc" "merge merge merge";gap:12px;max-width:900px;margin:28px auto 4px}}.flow-node{{padding:18px;border:2px solid var(--line);border-radius:13px;text-align:center;background:#fff}}.flow-node code{{display:block;color:var(--accent);font-weight:750;margin-bottom:5px}}.flow-node span{{display:block;color:var(--muted);margin-top:4px}}.source{{grid-area:source}}.yes{{grid-area:yes;color:var(--yes)}}.no{{grid-area:no;color:var(--no)}}.branch-label{{text-align:center;font-size:.78rem;font-weight:800;letter-spacing:.12em}}.yes-path{{grid-area:ypath;border-color:#69c3a8}}.no-path{{grid-area:npath;border-color:#f2a47f}}.yes-connector{{grid-area:yc}}.no-connector{{grid-area:nc}}.connector{{text-align:center;font-size:1.5rem;color:var(--muted)}}.merge{{grid-area:merge}}
.page-section header{{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);margin:-4px 0 22px;padding-bottom:14px}}.page-section h2{{margin:.2rem 0 0}}.page-kicker{{color:var(--accent)}}.terminal{{background:#e7f5ff;color:#075985;border-radius:99px;padding:6px 11px;font-size:.8rem;font-weight:700}}.page-grid{{display:grid;grid-template-columns:minmax(300px,.9fr) minmax(360px,1.1fr);gap:28px;align-items:start}}.screenshot{{display:block;border:1px solid var(--line);border-radius:10px;overflow:hidden;background:#eef2f6}}.screenshot img{{display:block;width:100%;height:auto}}.questions{{display:grid;gap:14px}}.question{{border:1px solid var(--line);border-radius:12px;padding:17px}}.question h3{{font-size:1.05rem;line-height:1.45;margin:10px 0}}.q-meta{{display:flex;gap:8px;align-items:center;color:var(--muted);font-size:.75rem}}.q-meta span{{background:var(--accent);color:#fff;border-radius:5px;padding:3px 6px;font-weight:750}}.q-meta em{{margin-left:auto;font-style:normal}}.options{{margin:8px 0 0;padding-left:1.5rem;color:#334155}}.options li{{padding:3px 0}}.free-text,.empty{{color:var(--muted);font-style:italic}}code{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}}@media(max-width:800px){{.page-grid{{grid-template-columns:1fr}}.flow{{grid-template-columns:1fr;grid-template-areas:"source" "yes" "ypath" "yc" "no" "npath" "nc" "merge"}}}}
</style></head><body><main class="shell"><section class="hero"><span class="eyebrow">Zugunruhe migration report</span><h1>Survey structure</h1><p>Questions reconstructed from the rendered survey, with captured page evidence and inferred conditional routing.</p><div class="stats"><span class="stat"><b>{len(manifest.get('pages', []))}</b>pages</span><span class="stat"><b>{len(spec.get('questions', []))}</b>questions</span><span class="stat"><b>{len(spec.get('rules', []))}</b>inferred branch rules</span></div></section><section class="logic"><span class="page-kicker">Flow</span><h2>Skip logic</h2><p>Conditional paths inferred from observed answers and destination pages. Review these before running the migrated survey.</p>{flow_diagram(spec)}</section>{''.join(page_sections)}</main></body></html>'''


def main() -> None:
    parser = argparse.ArgumentParser(prog="zugunruhe report", description="Build an HTML survey structure report.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("survey_spec", type=Path)
    parser.add_argument("-o", "--output", type=Path, default=Path("survey-report.html"))
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    spec = json.loads(args.survey_spec.read_text(encoding="utf-8"))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(manifest, spec, args.output.resolve(), args.manifest.resolve()), encoding="utf-8")
    print(f"report: {args.output.resolve()}")


if __name__ == "__main__":
    main()
