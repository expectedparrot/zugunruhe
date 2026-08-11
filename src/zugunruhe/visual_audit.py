from __future__ import annotations

import hashlib
import json
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.async_api import async_playwright


HUMANIZE_DOM_VERSION = "2026-08"
HUMANIZE_FIXTURE_HTML = """<!doctype html><html><body class="h-full">
<div id="root" class="h-full"><div class="edsl-survey-container min-h-screen">
<form><div class="survey-content">
<div class="edsl-progress"><div class="edsl-progress-track" role="progressbar"><div class="edsl-progress-fill"></div></div><span class="edsl-progress-label">0%</span></div>
<div class="edsl-question edsl-multiple-choice-question"><div class="edsl-question-text"><p>Example question</p></div>
<div class="edsl-options"><label class="edsl-option"><input class="edsl-radio" type="radio"><span class="edsl-option-label"><span class="edsl-option-text">Example option</span></span></label></div></div>
<input class="edsl-text-input" type="text"><input type="number"><textarea></textarea><select><option>One</option></select>
<input type="checkbox">
<button type="submit">Next</button></div></form><footer>Footer</footer>
</div></div></body></html>"""

ROLE_SELECTORS = {
    "body": "body",
    "container": ".edsl-survey-container",
    "question": ".edsl-question",
    "question_text": ".edsl-question-text",
    "option": ".edsl-option-label",
    "input": ".edsl-text-input",
    "primary_button": ".edsl-survey-container form button",
    "progress": ".edsl-progress-track",
}


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def css_digest(css: str) -> str:
    return hashlib.sha256(css.encode()).hexdigest()


def schema_css(schema_path: Path) -> str:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    try:
        css = schema["survey"]["custom_css"]
    except (KeyError, TypeError) as error:
        raise ValueError("Humanize schema must contain survey.custom_css.") from error
    if not isinstance(css, str) or not css.strip():
        raise ValueError("Humanize schema survey.custom_css must be a nonempty string.")
    return css


async def _audit_css(css: str, theme: dict[str, Any], screenshot: Path | None) -> dict[str, Any]:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1440, "height": 1000})
        await page.set_content(HUMANIZE_FIXTURE_HTML)
        result = await page.evaluate(
            """({css, roles, expected}) => {
              const style = document.createElement('style');
              style.textContent = css;
              document.head.appendChild(style);
              const selectorResults = [];
              const visit = rules => [...rules].forEach(rule => {
                if (rule.cssRules && rule.cssRules.length) return visit(rule.cssRules);
                if (!rule.selectorText) return;
                const selectors = rule.selectorText.split(',').map(value => value.trim());
                for (const selector of selectors) {
                  const query = selector.replace(/::[a-z-]+/gi, '').replace(/:(hover|focus|focus-visible|active|checked|disabled)\b/gi, '');
                  let count = 0;
                  try { count = document.querySelectorAll(query).length; } catch (_) {}
                  selectorResults.push({selector, query, count});
                }
              });
              visit(style.sheet.cssRules);
              const computed = {};
              const mismatches = [];
              const matchedRoles = {};
              for (const [role, selector] of Object.entries(roles)) {
                const element = document.querySelector(selector);
                if (!element) continue;
                matchedRoles[role] = selectorResults.some(item => {
                  try { return element.matches(item.query); } catch (_) { return false; }
                });
                const values = getComputedStyle(element);
                computed[role] = {};
                for (const [property, expectedValue] of Object.entries(expected[role] || {})) {
                  const actual = values.getPropertyValue(property).trim();
                  computed[role][property] = actual;
                  if (expectedValue && actual !== expectedValue) mismatches.push({role, property, expected: expectedValue, actual});
                }
              }
              return {selectors: selectorResults, computed, mismatches, matchedRoles};
            }""",
            {"css": css, "roles": ROLE_SELECTORS, "expected": theme},
        )
        if screenshot:
            screenshot.parent.mkdir(parents=True, exist_ok=True)
            await page.screenshot(path=screenshot, full_page=True)
        await browser.close()
    return result


def audit_css(css: str, theme: dict[str, Any] | None = None, screenshot: Path | None = None) -> dict[str, Any]:
    theme = theme or {}
    result = asyncio.run(_audit_css(css, theme, screenshot))
    unmatched = [item for item in result["selectors"] if item["count"] == 0]
    matched = [item for item in result["selectors"] if item["count"] > 0]
    required_roles = {role: selector for role, selector in ROLE_SELECTORS.items() if theme.get(role)}
    missing_roles = [role for role in required_roles if not result["matchedRoles"].get(role)]
    return {
        "dom_contract_version": HUMANIZE_DOM_VERSION,
        "selector_count": len(result["selectors"]),
        "matched_selector_count": len(matched),
        "unmatched_selectors": unmatched,
        "missing_required_roles": missing_roles,
        "computed_styles": result["computed"],
        "computed_style_mismatches": result["mismatches"],
        "verified": not unmatched and not missing_roles and not result["mismatches"],
    }


def verify_preview(survey: Path, schema: Path, preview_url: str, manifest: Path | None = None) -> tuple[Path, dict[str, Any]]:
    root = survey.parent.parent if survey.parent.name == "edsl" else survey.parent
    state_dir = root / ".zugunruhe"
    state_dir.mkdir(parents=True, exist_ok=True)
    theme_path = schema.parent / "theme.json"
    theme = json.loads(theme_path.read_text(encoding="utf-8")) if theme_path.exists() else {}
    css = schema_css(schema)
    screenshot = state_dir / "humanize-preview-audit.png"
    audit = audit_css(css, theme, screenshot)
    record = {
        "verified": audit["verified"],
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "preview_url": preview_url,
        "survey_sha256": file_digest(survey),
        "schema_sha256": file_digest(schema),
        "css_sha256": css_digest(css),
        "manifest_sha256": file_digest(manifest) if manifest and manifest.exists() else None,
        "screenshot": str(screenshot.relative_to(root)),
        "audit": audit,
    }
    path = state_dir / "preview-verification.json"
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return path, record


def valid_verification(survey: Path, schema: Path) -> tuple[bool, str, dict[str, Any] | None]:
    root = survey.parent.parent if survey.parent.name == "edsl" else survey.parent
    path = root / ".zugunruhe" / "preview-verification.json"
    if not path.exists():
        return False, f"No preview verification exists at {path}.", None
    record = json.loads(path.read_text(encoding="utf-8"))
    if not record.get("verified"):
        return False, "The latest preview audit did not pass.", record
    if record.get("survey_sha256") != file_digest(survey) or record.get("schema_sha256") != file_digest(schema):
        return False, "The survey or Humanize schema changed after preview verification.", record
    return True, "Preview verification matches the current survey and schema.", record
