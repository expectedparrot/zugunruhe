from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlparse

from playwright.async_api import Browser, BrowserContext, Page, async_playwright


@dataclass(frozen=True)
class Choice:
    group: str
    index: int
    label: str


@dataclass
class PageRecord:
    id: str
    path: list[list[dict[str, Any]]]
    url: str
    title: str
    text: str
    screenshot: str
    html: str
    inline_css: str
    inline_js: str
    assets: list[dict[str, str]]
    questions: list[dict[str, Any]]
    back_available: bool
    next_label: str | None
    theme: dict[str, Any]


def slug(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return clean[:48] or "asset"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


async def visible_button(page: Page, pattern: re.Pattern[str]):
    buttons = page.locator("button:visible, [role=button]:visible, input[type=button]:visible, input[type=submit]:visible")
    for i in range(await buttons.count()):
        item = buttons.nth(i)
        labels = [
            await item.inner_text(),
            await item.get_attribute("value"),
            await item.get_attribute("aria-label"),
            await item.get_attribute("title"),
        ]
        for candidate in labels:
            label = (candidate or "").strip()
            if pattern.search(label):
                return item, label
    return None, None


async def questions(page: Page) -> list[dict[str, Any]]:
    return await page.locator("section.question, .QuestionOuter, .question-row, [data-question-id], fieldset").evaluate_all(
        """roots => roots.filter(root => !roots.some(other => other !== root && other.contains(root))).flatMap((root, index) => {
          const controls = [...root.querySelectorAll('input, textarea, select')].filter(e => e.offsetParent !== null);
          if (!controls.length) return [];
          const heading = root.querySelector('.question-display, .QuestionText, .question-title-container, .question-title, legend, [role=heading]');
          const grid = root.querySelector('[role=grid]');
          if (grid) {
            const columns = [...grid.querySelectorAll('[role=columnheader]')].map(e => e.innerText.trim());
            const rows = [...grid.querySelectorAll('[role=row]')].filter(row => row.querySelector('[role=rowheader]') && row.querySelector('input'));
            const items = rows.map((row, rowIndex) => row.querySelector('[role=rowheader]')?.innerText.trim() || `Row ${rowIndex + 1}`);
            return [{index, name: `question_field_${grid.id || index + 1}`, text: (heading?.innerText || '').trim(),
              type: 'matrix', types: ['matrix'], items,
              options: columns.map(label => ({tag: 'input', type: 'radio', name: '', value: label, label}))}];
          }
          const options = controls.map(e => ({
            tag: e.tagName.toLowerCase(), type: e.type || '', name: e.name || '', value: e.value || '',
            label: (e.labels?.[0]?.innerText || e.closest('label, li, tr')?.innerText || e.getAttribute('aria-label') || '').trim()
          }));
          const types = [...new Set(options.map(x => x.type || x.tag))];
          const text = (heading?.innerText || root.innerText || '').trim();
          const choiceOptions = options.filter(option => option.type === 'radio' || option.type === 'checkbox');
          const textControls = controls.filter(control => control.matches('input[type=text], input[type=number], textarea'));
          const primary = {index, name: options[0].name || `question_${index + 1}`, text, types,
            options: choiceOptions.length ? choiceOptions : options};
          if (!choiceOptions.length || !textControls.length) return [primary];
          return [primary, ...textControls.map((control, textIndex) => {
            const label = control.getAttribute('aria-label') || control.labels?.[0]?.innerText || control.placeholder || '';
            return {index: `${index}_text_${textIndex}`, name: control.name || control.id || `question_${index + 1}_text_${textIndex + 1}`,
              text: label ? `${text} — ${label.trim()}` : `${text} — Additional response`, types: [control.type || control.tagName.toLowerCase()],
              options: [{tag: control.tagName.toLowerCase(), type: control.type || '', name: control.name || '', value: '', label: label.trim()}]};
          })];
        })"""
    )


async def theme_snapshot(page: Page) -> dict[str, Any]:
    """Capture portable computed styles rather than vendor-specific selectors."""
    return await page.evaluate(
        """() => {
          const pick = (...selectors) => selectors.map(s => document.querySelector(s)).find(Boolean);
          const props = (element, names) => {
            if (!element) return {};
            const style = getComputedStyle(element);
            return Object.fromEntries(names.map(name => [name, style.getPropertyValue(name)]).filter(([, value]) => value));
          };
          const text = ['font-family', 'font-size', 'font-weight', 'line-height', 'color'];
          const box = ['background-color', 'border-color', 'border-radius', 'border-width', 'box-shadow', 'padding'];
          const themed = document.querySelector('[style*="--smqr-"]');
          const variable = name => themed ? getComputedStyle(themed).getPropertyValue(name).trim() : '';
          return {
            viewport: {width: innerWidth, height: innerHeight},
            body: props(document.body, [...text, 'background-color']),
            container: props(pick('.SkinInner', '.survey-page-body', '.survey-page', 'main', 'form'), [...box, 'max-width', 'width', 'margin']),
            question: props(pick('.QuestionOuter', '.question-row', '[data-question-id]', 'fieldset'), [...text, ...box, 'margin-bottom']),
            question_text: props(pick('.QuestionText', '.question-title-container', '.question-title', 'legend', '[role=heading]'), text),
            option: props(pick('label', '.LabelWrapper', '.answer-option-cell'), [...text, 'padding', 'margin-bottom']),
            input: props(pick('input[type=text]', 'textarea', 'select'), [...text, ...box, 'height']),
            primary_button: props(pick('#NextButton', 'button[type=submit]', '.btn-primary', 'button'), [...text, ...box, 'min-height']),
            progress: props(pick('.ProgressBarFill', '[role=progressbar]', '.progress-bar'), ['background-color', 'color', 'height', 'border-radius']),
            branding: {
              logo_url: document.querySelector('.sm-logoImage-0-2-45, [class*=logoImage]')?.src || '',
              background_image: variable('--smqr-survey-page-background-image'),
              title_color: variable('--smqr-question-title-color'),
              title_size: variable('--smqr-question-title-font-size'),
              title_weight: variable('--smqr-question-title-font-weight'),
              primary_color: variable('--smqr-primary-accent-color'),
              page_background: variable('--smqr-primary-background-color'),
              answer_color: variable('--smqr-answer-color')
            }
          };
        }"""
    )


async def click_and_wait_for_page(page: Page, button, timeout: int) -> None:
    old_text = await page.locator("body").inner_text()
    await button.click()
    try:
        await page.wait_for_function(
            "oldText => document.body.innerText !== oldText", old_text, timeout=timeout
        )
    except Exception:
        pass
    await page.wait_for_timeout(500)


async def choices_for_page(page: Page) -> list[list[Choice]]:
    radios = page.locator("input[type=radio]:visible:enabled, .QuestionOuter:visible input[type=radio]:enabled")
    names = await radios.evaluate_all("es => [...new Set(es.map(e => e.name))]")
    groups: list[list[Choice]] = []
    for name in names:
        group = page.locator(f'input[type=radio][name="{name}"]:visible:enabled, .QuestionOuter:visible input[type=radio][name="{name}"]:enabled')
        labels = await group.evaluate_all(
            "es => es.map(e => { const label = e.labels?.[0] || e.closest('label'); const ids = (label?.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean); return (ids.map(id => document.getElementById(id)?.textContent || '').join(' ').trim() || label?.textContent || e.closest('li, tr')?.textContent || e.parentElement?.textContent || '').trim(); })"
        )
        groups.append([Choice(name, i, label) for i, label in enumerate(labels)])
    return groups


async def answer_page(page: Page, selected: list[dict[str, Any]] | None = None) -> list[Choice]:
    groups = await choices_for_page(page)
    chosen: list[Choice] = []
    selected_by_group = {x["group"]: x for x in (selected or [])}
    for options in groups:
        pick = selected_by_group.get(options[0].group)
        index = min(int(pick["index"]), len(options) - 1) if pick else len(options) // 2
        target = options[index]
        await page.locator(f'input[type=radio][name="{target.group}"]:visible:enabled, .QuestionOuter:visible input[type=radio][name="{target.group}"]:enabled').nth(index).evaluate("element => element.click()")
        chosen.append(target)

    checkboxes = page.locator("input[type=checkbox]:visible:enabled, .QuestionOuter:visible input[type=checkbox]:enabled")
    if await checkboxes.count():
        await checkboxes.first.evaluate("element => element.click()")

    texts = page.locator("input[type=text]:visible:enabled, input[type=number]:visible:enabled, textarea:visible:enabled")
    for i in range(await texts.count()):
        field = texts.nth(i)
        context = (await field.evaluate("e => (e.closest('.QuestionOuter, fieldset, li, tr')?.innerText || '').toLowerCase()"))
        value = "02139" if re.search(r"zip|postal", context) else "Sample response for survey path inspection."
        await field.fill(value)

    selects = page.locator("select:visible:enabled")
    for i in range(await selects.count()):
        select = selects.nth(i)
        values = await select.locator("option").evaluate_all("os => os.filter(o => o.value && !o.disabled).map(o => o.value)")
        if values:
            await select.select_option(values[len(values) // 2])
    return chosen


async def save_assets(page: Page, directory: Path) -> tuple[str, str, list[dict[str, str]]]:
    inline_css = "\n\n".join(await page.locator("style").all_text_contents())
    inline_js = "\n\n".join(await page.locator("script:not([src])").all_text_contents())
    urls = await page.evaluate(
        """() => [...new Set([
          ...[...document.querySelectorAll('link[rel=stylesheet][href]')].map(e => e.href),
          ...[...document.querySelectorAll('script[src]')].map(e => e.src)
        ])]"""
    )
    assets: list[dict[str, str]] = []
    asset_dir = directory / "assets"
    asset_dir.mkdir(exist_ok=True)
    for url in urls:
        try:
            response = await page.context.request.get(url, timeout=20_000)
            content_type = response.headers.get("content-type", "")
            if not response.ok or not re.search(r"css|javascript|ecmascript|text/plain", content_type, re.I):
                continue
            body = await response.text()
            ext = ".css" if "css" in content_type or urlparse(url).path.endswith(".css") else ".js"
            name = f"{slug(Path(urlparse(url).path).stem)}-{digest(url)}{ext}"
            (asset_dir / name).write_text(body, encoding="utf-8")
            assets.append({"url": url, "file": f"assets/{name}", "content_type": content_type})
        except Exception as error:
            assets.append({"url": url, "error": str(error)})
    return inline_css, inline_js, assets


async def capture(page: Page, out: Path, number: int, path: list[list[dict[str, Any]]]) -> PageRecord:
    page_id = f"page-{number:03d}-{digest(await page.locator('body').inner_text())}"
    screenshot = f"{page_id}.png"
    html_name = f"{page_id}.html"
    css_name = f"{page_id}-inline.css"
    js_name = f"{page_id}-inline.js"
    await page.screenshot(path=out / screenshot, full_page=True)
    (out / html_name).write_text(await page.content(), encoding="utf-8")
    inline_css, inline_js, assets = await save_assets(page, out)
    (out / css_name).write_text(inline_css, encoding="utf-8")
    (out / js_name).write_text(inline_js, encoding="utf-8")
    back, _ = await visible_button(page, re.compile(r"^(back|previous)( page)?$", re.I))
    _, next_label = await visible_button(page, re.compile(r"^(next|continue|submit|finish)( page)?$", re.I))
    return PageRecord(page_id, path, page.url, await page.title(), await page.locator("body").inner_text(), screenshot,
                      html_name, css_name, js_name, assets, await questions(page), back is not None, next_label,
                      await theme_snapshot(page))


async def replay(browser: Browser, url: str, path: list[list[dict[str, Any]]], timeout: int) -> tuple[BrowserContext, Page]:
    context = await browser.new_context(viewport={"width": 1440, "height": 1000})
    page = await context.new_page()
    await page.goto(url, wait_until="networkidle", timeout=timeout)
    for selected in path:
        await answer_page(page, selected)
        next_button, label = await visible_button(page, re.compile(r"^(next|continue)( page)?$", re.I))
        if not next_button:
            break
        await click_and_wait_for_page(page, next_button, timeout)
    return context, page


async def crawl(args: argparse.Namespace) -> Path:
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    records: list[PageRecord] = []
    seen: set[str] = set()
    queue: list[list[list[dict[str, Any]]]] = [[]]
    failures: dict[str, int] = {}
    failed_paths: list[dict[str, Any]] = []
    hostname = (urlparse(args.url).hostname or "").lower()
    platform = "qualtrics" if "qualtrics" in hostname else "surveymonkey" if "surveymonkey" in hostname else "unknown"
    manifest_path = out / "manifest.json"

    def checkpoint() -> None:
        manifest = {
            "survey_url": args.url,
            "source_platform": platform,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "page_count": len(records),
            "traversal_complete": not queue and not failed_paths and args.max_pages is None and args.max_branches is None,
            "remaining_paths": len(queue),
            "failed_paths": failed_paths,
            "diagnostic_limits": {"max_pages": args.max_pages, "max_branches": args.max_branches},
            "pages": [asdict(record) for record in records],
        }
        temporary = manifest_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        temporary.replace(manifest_path)

    checkpoint()

    async with async_playwright() as manager:
        browser = await manager.chromium.launch(headless=not args.headed)
        while queue and (args.max_pages is None or len(records) < args.max_pages):
            path = queue.pop(0)
            context = None
            try:
                context, page = await replay(browser, args.url, path, args.timeout)
                fingerprint = digest(await page.locator("body").inner_text())
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)
                record = await capture(page, out, len(records) + 1, path)
                records.append(record)
                print(f"captured {record.id}: {record.next_label or 'terminal page'}")

                groups = await choices_for_page(page)
                default = await answer_page(page)
                next_button, label = await visible_button(page, re.compile(r"^(next|continue)( page)?$", re.I))
                if not next_button:
                    continue

                default_step = [asdict(x) for x in default]
                queue.append(path + [default_step])

                # Prefer Back when exposed, but fresh-context replay also lets us probe
                # alternate paths on surveys whose theme disables backward navigation.
                await click_and_wait_for_page(page, next_button, args.timeout)
                back, _ = await visible_button(page, re.compile(r"^(back|previous)( page)?$", re.I))
                branches = 0
                for group_index, options in enumerate(groups):
                    for option in options:
                        if option.index == default[group_index].index:
                            continue
                        variant = list(default_step)
                        variant[group_index] = asdict(option)
                        queue.append(path + [variant])
                        branches += 1
                        if args.max_branches is not None and branches >= args.max_branches:
                            break
                    if args.max_branches is not None and branches >= args.max_branches:
                        break
            except Exception as error:
                key = json.dumps(path, sort_keys=True)
                failures[key] = failures.get(key, 0) + 1
                if failures[key] < args.path_retries:
                    queue.append(path)
                else:
                    failed_paths.append({"path": path, "attempts": failures[key], "error": str(error)})
                print(f"path replay failed ({failures[key]}/{args.path_retries}): {error}", file=sys.stderr)
            finally:
                if context is not None:
                    await context.close()
                checkpoint()
        await browser.close()

    checkpoint()
    return manifest_path


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="zugunruhe inspect", description="Capture and inspect a hosted survey.")
    result.add_argument("url", help="Survey URL to inspect")
    result.add_argument("-o", "--output", default="zugunruhe-output", help="Output directory")
    result.add_argument("--max-pages", type=int, default=None, help="Optional diagnostic cap; by default traversal has no page limit")
    result.add_argument("--max-branches", type=int, default=None, help="Optional diagnostic cap on alternate answers; default is exhaustive")
    result.add_argument("--timeout", type=int, default=60_000, help="Navigation timeout in milliseconds")
    result.add_argument("--path-retries", type=int, default=3, help="Replay attempts before recording a failed path")
    result.add_argument("--headed", action="store_true", help="Show the browser while crawling")
    return result


def inspect_main(argv: Sequence[str] | None = None) -> Path:
    args = parser().parse_args(argv)
    return asyncio.run(crawl(args))


def main(argv: Sequence[str] | None = None) -> int:
    from .workflow import main as workflow_main

    return workflow_main(argv)


if __name__ == "__main__":
    main()
