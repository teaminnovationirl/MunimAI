"""Build docs/MunimAI_Tech4Bharat_2026_Final_v2.pptx from the original deck.

Keeps the original untouched. Adds three slides after slide 11 (prototype screenshots,
the golden demo month in rupees, test evidence), corrects slide 11 to what actually runs,
and fills speaker-note placeholders on slides 3, 11 and 13.

Run (from D:\\munimai, after dot-sourcing scripts/dev-env.ps1):
  uv run --no-project --python 3.12 --with python-pptx --with pillow python scripts/build_deck.py
  ... add  --demo-url https://<owner>-munimai.hf.space  once the Space is live.
"""

from __future__ import annotations

import argparse
import copy
import io
import zipfile
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "MunimAI_Tech4Bharat_2026_Final.pptx"
OUT = ROOT / "docs" / "MunimAI_Tech4Bharat_2026_Final_v2.pptx"
SHOTS = ROOT / "docs" / "screenshots"
ASSETS = ROOT / ".tmp" / "deck-assets"
REPO_URL = "https://github.com/teaminnovationirl/MunimAI"

FONT = "Book Antiqua"
T = MSO_THEME_COLOR
MAROON, MARIGOLD, TEAL, ORANGE, SLATE = T.ACCENT_1, T.ACCENT_2, T.ACCENT_3, T.ACCENT_4, T.ACCENT_5
ICON = {
    "whatsapp": "image18.png",
    "usercheck": "image20.png",
    "rupee": "image4.png",
    "check": "image27.png",
    "flask": "image28.png",
    "target": "image29.png",
}


# --------------------------------------------------------------------------- helpers
def crop_to_box(name: str, left: int, top: int, right: int, box_w: float, box_h: float) -> Path:
    """Crop a screenshot so its aspect ratio matches the target picture box exactly."""
    img = Image.open(SHOTS / name)
    height = round((right - left) * box_h / box_w)
    out = ASSETS / f"crop-{name}"
    img.crop((left, top, right, min(top + height, img.height))).save(out)
    return out


def strip_style(shape) -> None:
    """Drop python-pptx's default p:style so shapes stay flat like the original deck."""
    style = shape._element.find(qn("p:style"))
    if style is not None:
        shape._element.remove(style)


def box(slide, x, y, w, h, color, *, shape=MSO_SHAPE.ROUNDED_RECTANGLE, adj=0.04571, name=""):
    shp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    strip_style(shp)
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        shp.adjustments[0] = adj
    shp.fill.solid()
    shp.fill.fore_color.theme_color = color
    shp.line.fill.background()
    if name:
        shp.name = name
    return shp


def style_run(run, size, color=T.TEXT_1, bold=False, italic=False):
    f = run.font
    f.name = FONT
    f.size = Pt(size)
    f.bold = bold
    f.italic = italic
    f.color.theme_color = color


def text(slide, x, y, w, h, paras, *, size=11.5, anchor=MSO_ANCHOR.TOP, name="", bullets=False):
    """paras: list of paragraphs; each paragraph is a list of (text, opts) runs."""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    for i, runs in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        if bullets:
            ppr = p._p.get_or_add_pPr()
            ppr.set("marL", "228600")
            ppr.set("indent", "-228600")
            spc = ppr.makeelement(qn("a:spcAft"), {})
            spc.append(ppr.makeelement(qn("a:spcPts"), {"val": "500"}))
            buclr = ppr.makeelement(qn("a:buClr"), {})
            buclr.append(ppr.makeelement(qn("a:schemeClr"), {"val": "accent1"}))
            ppr.append(spc)
            ppr.append(buclr)
            ppr.append(ppr.makeelement(qn("a:buSzPct"), {"val": "100000"}))
            ppr.append(ppr.makeelement(qn("a:buChar"), {"char": "\u2022"}))
        for content, opts in runs:
            r = p.add_run()
            r.text = content
            style_run(
                r,
                opts.get("size", size),
                opts.get("color", T.TEXT_1),
                opts.get("bold", False),
                opts.get("italic", False),
            )
    return tb


def icon_circle(slide, x, y, color, icon, name):
    box(slide, x, y, 0.45, 0.45, color, shape=MSO_SHAPE.OVAL, name=f"{name} circle")
    with zipfile.ZipFile(SRC) as deck:
        data = io.BytesIO(deck.read(f"ppt/media/{ICON[icon]}"))
    pic = slide.shapes.add_picture(
        data, Inches(x + 0.11), Inches(y + 0.11), Inches(0.23), Inches(0.23)
    )
    pic.name = f"{name} icon"
    pic._element.nvPicPr.cNvPr.set("descr", "")


def screenshot(slide, path: Path, x, y, w, h, alt, name):
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    pic.name = name
    pic._element.nvPicPr.cNvPr.set("descr", alt)
    pic.line.color.rgb = RGBColor(0xD1, 0xD5, 0xDB)
    pic.line.width = Pt(0.75)
    return pic


def new_slide(prs, template, title: str):
    """New slide on the template's layout, with the template's exact title and slide number."""
    slide = prs.slides.add_slide(template.slide_layout)
    tree = slide.shapes._spTree
    for ph in list(slide.placeholders):
        tree.remove(ph._element)
    for shp in template.shapes:
        if shp.name in ("Text 0", "Slide Number Placeholder 0"):
            tree.append(copy.deepcopy(shp._element))
    title_shape = next(s for s in slide.shapes if s.name == "Text 0")
    title_shape.text_frame.paragraphs[0].runs[0].text = title
    return slide


def set_runs(shape, *texts: str) -> None:
    """Replace run texts in the first paragraph, keeping each run's formatting."""
    runs = shape.text_frame.paragraphs[0].runs
    for run, t in zip(runs, texts, strict=False):
        run.text = t
    for run in runs[len(texts) :]:
        run._r.getparent().remove(run._r)


NOTES_TEMPLATE = None  # notes slide whose body placeholder new notes pages copy


def set_notes(slide, body: str) -> None:
    notes = slide.notes_slide
    if notes.notes_placeholder is None and NOTES_TEMPLATE is not None:
        src = NOTES_TEMPLATE.notes_placeholder
        notes.shapes._spTree.append(copy.deepcopy(src._element))
    notes.notes_text_frame.text = body


B = {"bold": True, "color": MAROON}  # inline highlight, same as the deck's figures


# --------------------------------------------------------------------------- slides
def fix_slide_11(s11, demo_url: str | None) -> None:
    rows = {
        "Stack tech 1": "Chat simulator today; WhatsApp Cloud API adapter for allow-listed numbers",
        "Stack tech 2": "React, TypeScript & Tailwind multi-client review workspace",
        "Stack tech 3": "Python FastAPI, LangGraph with Postgres checkpoints, job worker",
        "Stack tech 4": "Gemini vision with schema checks, GSTIN & tax-total validators",
        "Stack tech 5": "Versioned rules corpus with effective dates, Postgres full-text search",
        "Stack tech 6": "PostgreSQL ledgers in integer paise, hash-chained audit log",
    }
    for shp in s11.shapes:
        if shp.name in rows:
            set_runs(shp, rows[shp.name])
        elif shp.name == "Live text":
            set_runs(
                shp,
                "Bill reading, GSTR-2B mismatch detection with supplier drafts, e-way bill "
                "drafts, cited rule answers, GSTR-3B with Rule 88A set-off, one-tap approvals",
            )
        elif shp.name == "Sim text":
            set_runs(
                shp,
                "Simulated sandbox: ",
                "GST portal, GSTR-2B feed & e-way bill API behind an HTTP boundary; "
                "no real government calls",
            )
        elif shp.name == "TextBox 34":
            runs = shp.text_frame.paragraphs[0].runs
            if demo_url:
                labels = ("Demo: ", demo_url.removeprefix("https://"), "     Code: ")
                targets = (None, demo_url, None)
            else:
                labels = ("Code & live demo link: ", "", "")
                targets = (None, None, None)
            repo = REPO_URL.removeprefix("https://")
            texts = [*labels, repo]
            for run, t, link in zip(runs, texts, (*targets, REPO_URL), strict=True):
                run.text = t
                run.font.italic = False
                if link:
                    run.font.color.theme_color = MAROON
                    run.hyperlink.address = link
            for run in list(runs):
                if run.text == "":
                    run._r.getparent().remove(run._r)
    set_notes(
        s11,
        "Time: about 30 seconds.\n"
        "Say: This is the stack and what runs in the prototype today: bill reading, "
        "reconciliation, e-way bill drafts, cited rule answers and GSTR-3B drafts, all against "
        "a simulated GST portal and e-way bill API. Nothing reaches a supplier or the portal "
        "until a person approves it. The next three slides show it working.",
    )


def slide_prototype(prs, tpl) -> None:
    s = new_slide(prs, tpl, "The prototype, working end to end")
    h = 2.8
    lw = 3.54
    rx = 0.5 + lw + 0.3
    rw = 9.5 - rx
    sim = crop_to_box("07-simulator.png", 400, 105, 1330, lw, h)
    rec = crop_to_box("04-recon.png", 97, 228, 1330, rw, h)
    screenshot(
        s,
        sim,
        0.5,
        1.12,
        lw,
        h,
        "Owner chat in Kannada with a cited answer on cement GST, and the agent feed",
        "Shot owner",
    )
    screenshot(
        s,
        rec,
        rx,
        1.12,
        rw,
        h,
        "ITC reconciliation: claimable credit, credit at risk and mismatch categories",
        "Shot accountant",
    )
    cy, ch = 4.07, 0.9
    for x, w, color, icon, head, body, name in (
        (
            0.5,
            lw,
            MAROON,
            "whatsapp",
            "Owner, on chat",
            "Kannada, Hindi or English; every agent step shown in plain words",
            "Owner",
        ),
        (
            rx,
            rw,
            TEAL,
            "usercheck",
            "Accountant, in the workspace",
            "Credit at risk in rupees, supplier reminders waiting for approval, returns to file",
            "Accountant",
        ),
    ):
        box(s, x, cy, w, ch, T.BACKGROUND_2, name=f"{name} card")
        icon_circle(s, x + 0.15, cy + 0.15, color, icon, name)
        text(
            s,
            x + 0.72,
            cy + 0.1,
            w - 0.87,
            0.3,
            [[(head, {"bold": True, "color": color, "size": 12.5})]],
            anchor=MSO_ANCHOR.MIDDLE,
            name=f"{name} head",
        )
        text(s, x + 0.72, cy + 0.42, w - 0.87, 0.42, [[(body, {})]], size=11, name=f"{name} text")
    set_notes(
        s,
        "Time: about 30 seconds.\n"
        "Say: On the left is the owner's side. The owner sends a bill photo or asks a question "
        "in Kannada, and every step the agents take is shown in plain words. Here the owner "
        "pasted an OTP by mistake: MunimAI erased it and warned them. On the right is the "
        "accountant's workspace: claimable credit, credit at risk and every mismatch, in rupees.",
    )


def slide_month(prs, tpl) -> None:
    s = new_slide(prs, tpl, "One demo month, in rupees")
    events = (
        (
            "12 Nov",
            [
                ("Cement billed at 28% GST, not 18%: ", {}),
                ("Rs 3,400", B),
                (" overcharge flagged, rule cited", {}),
            ],
        ),
        ("14 Nov", [("Blurry bill photo refused before any AI call; the retake was read", {})]),
        ("18 Nov", [("Wrong lorry number caught before dispatch; sandbox e-way bill ready", {})]),
        (
            "8 Dec",
            [
                ("Three suppliers had not uploaded bills: ", {}),
                ("Rs 34,200", B),
                (" credit at risk", {}),
            ],
        ),
        (
            "10 Dec",
            [
                ("Owner approved one Kannada reminder; supplier uploaded: ", {}),
                ("Rs 21,600", B),
                (" kept", {}),
            ],
        ),
        ("15 Dec", [("Accountant filed GSTR-3B in the sandbox, Rule 88A set-off applied", {})]),
    )
    for i, (date, runs) in enumerate(events):
        y = 1.12 + i * 0.6
        box(
            s,
            0.5,
            y,
            4.6,
            0.5,
            T.BACKGROUND_2 if i % 2 == 0 else T.BACKGROUND_1,
            adj=0.14815,
            name=f"Event row {i + 1}",
        )
        text(
            s,
            0.65,
            y,
            0.75,
            0.5,
            [[(date, {"bold": True, "color": MAROON, "size": 12})]],
            anchor=MSO_ANCHOR.MIDDLE,
            name=f"Event date {i + 1}",
        )
        text(
            s,
            1.45,
            y,
            3.55,
            0.5,
            [runs],
            size=11,
            anchor=MSO_ANCHOR.MIDDLE,
            name=f"Event text {i + 1}",
        )
    text(
        s,
        0.5,
        4.75,
        4.6,
        0.22,
        [
            [
                (
                    "Fictional shop in Hubballi. Every figure is computed by code and pinned by tests.",
                    {"italic": True, "color": SLATE, "size": 9.5},
                )
            ]
        ],
        name="Month source",
    )

    box(s, 5.4, 1.12, 4.1, 1.55, T.BACKGROUND_2, name="Cash card")
    icon_circle(s, 5.58, 1.25, TEAL, "rupee", "Cash")
    text(
        s,
        6.15,
        1.25,
        3.25,
        0.45,
        [[("November GSTR-3B, cash to pay", {"bold": True, "color": TEAL, "size": 14})]],
        anchor=MSO_ANCHOR.MIDDLE,
        name="Cash head",
    )
    text(
        s,
        5.58,
        1.74,
        3.8,
        0.48,
        [[("Rs 19,010", {"bold": True, "color": MAROON, "size": 28})]],
        anchor=MSO_ANCHOR.MIDDLE,
        name="Cash figure",
    )
    text(
        s,
        5.58,
        2.24,
        3.8,
        0.36,
        [[("instead of ", {}), ("Rs 40,610", B), (" without the supplier follow-up", {})]],
        size=11,
        name="Cash text",
    )
    pw, ph = 4.1, 1.88
    ret = crop_to_box("06-returns.png", 105, 470, 711, pw, ph)
    screenshot(
        s,
        ret,
        5.4,
        2.82,
        pw,
        ph,
        "GSTR-3B summary with Rule 88A set-off: cash payable Rs 19,010, cash saved Rs 21,600",
        "Shot returns",
    )
    text(
        s,
        5.4,
        4.75,
        4.1,
        0.22,
        [
            [
                (
                    "Sandbox GSTR-3B draft, waiting for the accountant's approval",
                    {"italic": True, "color": SLATE, "size": 9.5},
                )
            ]
        ],
        name="Returns caption",
    )
    set_notes(
        s,
        "Time: about 40 seconds.\n"
        "Say: This is one month for a fictional cement and hardware shop in Hubballi, run "
        "end to end in the prototype. MunimAI caught a cement bill charged at 28% instead of "
        "18%, a Rs 3,400 overcharge, and cited the notification. Before the GSTR-1 date three "
        "suppliers had not uploaded bills, so Rs 34,200 of credit was at risk. The owner approved "
        "one reminder in Kannada, that supplier uploaded, and Rs 21,600 of credit was kept. "
        "So the shop pays Rs 19,010 in cash tax instead of Rs 40,610. Every figure here is "
        "computed by code and checked to the paisa by our tests.",
    )


def slide_tests(prs, tpl) -> None:
    s = new_slide(prs, tpl, "Tested, not just demoed")
    stats = (
        ("95", "backend tests, incl. all 15 invariants and the golden month to the paisa"),
        ("12", "browser runs of the judge's path, end to end with Playwright"),
        ("9", "frontend unit tests: money, safety badges, agent feed"),
        ("6/6", "smoke checks that pass against any deployed URL"),
    )
    w = (9.0 - 3 * 0.3) / 4
    for i, (num, label) in enumerate(stats):
        x = 0.5 + i * (w + 0.3)
        box(s, x, 1.12, w, 1.45, T.BACKGROUND_2, name=f"Stat card {i + 1}")
        text(
            s,
            x + 0.18,
            1.2,
            w - 0.36,
            0.6,
            [[(num, {"bold": True, "color": MAROON, "size": 32})]],
            anchor=MSO_ANCHOR.MIDDLE,
            name=f"Stat figure {i + 1}",
        )
        text(
            s,
            x + 0.18,
            1.82,
            w - 0.36,
            0.66,
            [[(label, {})]],
            size=10.5,
            name=f"Stat label {i + 1}",
        )

    cards = (
        (
            0.5,
            TEAL,
            "check",
            "Built so a person decides",
            (
                "No reminder, e-way bill or filing goes out without an approval",
                "OTPs and portal passwords are erased before anything is stored",
                "Rule answers cite a notification, or MunimAI stays silent",
            ),
            "Guard",
        ),
        (
            5.15,
            MARIGOLD,
            "flask",
            "Runs with or without AI keys",
            (
                "Mock mode runs the whole month with no keys; CI uses it",
                "Live mode reads bill photos with Gemini vision, under a spend cap",
                "One Docker image holds the app, the job worker and Postgres",
            ),
            "Modes",
        ),
    )
    for x, color, icon, head, lines, name in cards:
        box(s, x, 2.8, 4.35, 2.15, T.BACKGROUND_2, name=f"{name} card")
        icon_circle(s, x + 0.18, 2.95, color, icon, name)
        head_color = TEAL if color == TEAL else ORANGE
        text(
            s,
            x + 0.75,
            2.95,
            3.45,
            0.45,
            [[(head, {"bold": True, "color": head_color, "size": 14})]],
            anchor=MSO_ANCHOR.MIDDLE,
            name=f"{name} head",
        )
        text(
            s,
            x + 0.22,
            3.55,
            3.95,
            1.3,
            [[(ln, {})] for ln in lines],
            size=11.5,
            bullets=True,
            name=f"{name} list",
        )
    set_notes(
        s,
        "Time: about 25 seconds.\n"
        "Say: We did not only build a demo, we tested it. 95 backend tests cover the tax maths, "
        "all 15 safety rules, and the whole demo month checked to the paisa. 12 browser tests "
        "walk the path a judge would take. And the safety rules are in code: nothing goes out "
        "without a person's approval, OTPs are erased, and every rule answer is cited or silent.",
    )


# --------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo-url", default=None, help="live demo URL, once deployed")
    args = ap.parse_args()
    ASSETS.mkdir(parents=True, exist_ok=True)

    prs = Presentation(str(SRC))
    s3, s11, s13 = prs.slides[2], prs.slides[10], prs.slides[12]
    global NOTES_TEMPLATE
    NOTES_TEMPLATE = s11.notes_slide
    fix_slide_11(s11, args.demo_url)

    slide_prototype(prs, s11)
    slide_month(prs, s11)
    slide_tests(prs, s11)

    # Move the three new slides (appended at the end) to sit right after slide 11.
    sld_ids = prs.slides._sldIdLst
    new = list(sld_ids)[-3:]
    for offset, el in enumerate(new):
        sld_ids.remove(el)
        sld_ids.insert(11 + offset, el)

    set_notes(
        s3,
        "Time: about 35 seconds.\n"
        "Say: This is not just the problem statement. 10.3 crore micro enterprises are "
        "registered on Udyam. Since 2022 a buyer gets input credit only if the supplier uploads "
        "the bill, and a late GSTR-3B costs Rs 50 a day plus interest. We spoke to 8 owners and "
        "3 GST practitioners in Hubballi-Dharwad from 10 to 14 December. 7 of the 8 owners send "
        "their bills around the 8th to 10th, which leaves under 48 hours before GSTR-1, and all 3 "
        "practitioners spend most of filing week sorting blurry photos.",
    )
    set_notes(
        s13,
        "Time: about 30 seconds.\n"
        "Say: Each owner pays Rs 199 to 299 a month. Serving an owner costs us about Rs 55, so "
        "after the accountant's share of about Rs 50 we keep about Rs 144. We break even at "
        "1,000 paying owners. We are asking for Rs 15 lakh for GSP and WhatsApp API integration, "
        "production cloud and AI credits, DPDP compliance and pilot onboarding, to reach 1,000 "
        "owners and 65 accountants by Month 12.",
    )
    # Stale authoring reminders in the notes ("Before submitting: ...") come out everywhere.
    for slide in prs.slides:
        if not slide.has_notes_slide or slide.notes_slide.notes_text_frame is None:
            continue
        tf = slide.notes_slide.notes_text_frame
        for para in list(tf.paragraphs):
            if para.text.strip().startswith("Before submitting") and len(tf.paragraphs) > 1:
                para._p.getparent().remove(para._p)
    # Slide 9: the e-way checks are GSTIN, PIN, distance and vehicle number; we do not claim
    # validation against an official NIC schema.
    for shp in prs.slides[8].shapes:
        if shp.has_text_frame:
            for para in shp.text_frame.paragraphs:
                for run in para.runs:
                    if "vehicle against the NIC JSON schema" in run.text:
                        run.text = run.text.replace(
                            "vehicle against the NIC JSON schema", "vehicle number"
                        )
    prs.save(str(OUT))
    print(f"wrote {OUT} with {len(prs.slides)} slides")


if __name__ == "__main__":
    main()
