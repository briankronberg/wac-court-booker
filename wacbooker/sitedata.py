"""The club site's addresses, ids, page scripts and the pure helpers that read its pages."""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime

from . import clubtime, hours, paths
from .engine import Slot


def why(e: BaseException, n: int = 120) -> str:
    """First non-blank line of str(e), cut to n chars. Never empty: falls back to
    "timed out" for timeouts, else the exception class name."""
    for line in str(e).splitlines():
        if line.strip():
            return line.strip()[:n]
    return "timed out" if isinstance(e, (asyncio.TimeoutError, TimeoutError)) else type(e).__name__


BASE ="https://hnd-p-ols.spectrumng.net/LCRAC"
LOGIN_URL = BASE + "/Login.aspx"
HOME_URL = BASE + "/Home.aspx"
BUDDY_URL = BASE + "/Members/Buddy/MemberBuddy.aspx?isKiosk=False&pname=Account%20Information@My%20Buddy%20List&pid=ACI,ABD"
REPORT_URL = (BASE + "/Members/Reports/ReservationReport.aspx"
              "?isKiosk=False&pname=Account%20Information@Reservation%20Report&pid=ACI,ARR")
GRID_URL = (BASE + "/Members/Scheduler/BookSchedule.aspx?siteid=758"
            "&catid=12da3b14-effb-4a17-8a40-3e3aac6de380&provid=0&serviceid={svc}&d={d}&du={du}")

# Services per play type. Singles has a regular and a Prime Time service;
# use the one that lists the requested start.
SERVICES = {
    "doubles": [("1 Doubles", "a9c0c426-cfe9-458e-b598-8be39e874b09")],
    "singles": [("2 Singles", "6c670067-2e76-40ab-bff1-b37ab0ee6fb3"),
                ("3.1 Primetime Singles", "3b39d597-4202-4680-9120-73d3080a5201")],
}
RESOURCE_TO_COURT = {"1": 2, "92": 3, "93": 4, "94": 5, "95": 6, "96": 8, "97": 9, "98": 10}
COURT_TO_RESOURCE = {c: r for r, c in RESOURCE_TO_COURT.items()}
COURT_WORDS = {10: "ten"}
PROVIDER_TO_MACHINE = {"442": "genie", "121": "regular"}

# Court sheet data: JSON web service (Library/OlsService.asmx), one call per day.
SITE_ID = "758"
API_PATH = "/LCRAC/Library/OlsService.asmx/"
DAY_MINUTES = 1440
# Minutes after midnight: slots start at or after FIRST_START and end by LAST_END.
FIRST_START, LAST_END = 5 * 60, 22 * 60

# Ball machines: each has a provider id and (service name, guid, numeric id) for
# regular hours, then Prime Time. Machines go only on MACHINE_COURTS.
MACHINES = {
    "genie": {"label": "Genie ball machine", "short": "Genie", "provider": "442", "provider_name": "Genie M.",
              "services": [("3.01 Genie Ball Machine", "8f3e617f-fe3a-496b-8203-75c5dc6b4c93", 1064),
                           ("3.22 Primetime Genie Ball Machine", "cad5296f-bcf2-415b-98b7-c8d4cc025f97", 1065)]},
    "regular": {"label": "regular ball machine", "short": "Regular", "provider": "121", "provider_name": "Ball M.",
                "services": [("3 Ball Machine", "1b21354d-1408-49e1-9afa-3b91d7bdab8b", 113),
                             ("3.2 Primetime Ball Machine", "0914820e-799e-43f2-a07b-4310676ff317", 1022)]},
}
RESOURCE_NAMES = {c: f"Tennis court {COURT_WORDS.get(c, c)}" for c in RESOURCE_TO_COURT.values()}
FAMILY_URL = BASE + "/Members/Scheduler/AddFamilyMembersScheduler.aspx?showOfflineMessage=true"
MACHINE_COURTS = (2, 3, 8, 9, 10)

JS_API = r"""async ([url, body]) => {
  const r = await fetch(url, {method: 'POST', credentials: 'same-origin',
    headers: {'Content-Type': 'application/json; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest'},
    body: JSON.stringify(body)});
  return {status: r.status, url: r.url, text: await r.text()}; }"""


def minutes(avail: list[dict] | None) -> list[bool]:
    """Web service day (1440 {TimeId, IsAvailable}) to 1440 flags, index = minute after midnight."""
    out = [False] * DAY_MINUTES
    for a in avail or []:
        t = a.get("TimeId")
        if isinstance(t, int) and 0 <= t < DAY_MINUTES:
            out[t] = bool(a.get("IsAvailable"))
    return out


def both(*days: list[bool]) -> list[bool]:
    """Per minute: free only where every given day is free."""
    return [all(d[i] for d in days) for i in range(DAY_MINUTES)]


def machine_service(key: str, date: str, start: int, length: int) -> tuple:
    """Machine's service (name, guid, id) for the slot: Prime Time if the slot is wholly in Prime Time.
    date m/d/Y; start, length in minutes."""
    m, d, y = (int(x) for x in date.split("/"))
    from datetime import date as _date
    day = _date(y, m, d)
    pieces = clubtime.split_prime(day.weekday(), start, length)
    prime = len(pieces) == 1 and pieces[0].prime and not hours.holiday(day)
    return MACHINES[key]["services"][1 if prime else 0]


def free_for(day: list[bool], start: int, length: int) -> bool:
    """True if minutes [start, start+length) all free and inside the day."""
    return 0 <= start and start + length <= DAY_MINUTES and all(day[start:start + length])


def open_starts(day: list[bool], length: int = 30, step: int = 30) -> list[int]:
    """Start minutes in [FIRST_START, LAST_END - length] every step min where the slot is free."""
    return [m for m in range(FIRST_START, LAST_END - length + 1, step) if free_for(day, m, length)]

SHIM = ("window.confirm=()=>true;window.alert=(m)=>{};window.prompt=()=>'yes';"
        "window.__wacShim=Date.now();'shim'")

JS_SLOTS = r"""() => { const seen = new Set(), out = [];
  for (const a of document.querySelectorAll('a[key=B_ADD_TO_CART]')) {
    const k = [a.getAttribute('st'), a.getAttribute('et'), a.getAttribute('r'), a.getAttribute('d')].join('|');
    if (seen.has(k)) continue; seen.add(k);
    const tr = a.closest('tr');
    out.push({st: +a.getAttribute('st'), et: +a.getAttribute('et'), r: a.getAttribute('r'),
              d: a.getAttribute('d'), row: tr ? tr.innerText.replace(/\s+/g, ' ').trim().slice(0, 120) : ''});
  } return out; }"""

JS_GRID_MESSAGE = r"""() => { const t = document.body ? document.body.innerText : '';
  const m = t.match(/[^\n]*(?:is not available|not available on the selected date)[^\n]*/i);
  return m ? m[0].trim().slice(0, 200) : ''; }"""

# True when every court in lstResource is selected. Courts 8-10 list only then.
JS_ALL_COURTS = r"""() => { const r = document.querySelector('select[id$="lstResource"]');
  return !r || Array.from(r.options).every(o => o.selected); }"""

# Search with all courts selected, from the latest start <= want (null: whole day).
# Returns that start (-1 for whole day), 'none' if no start qualifies, null if controls missing.
JS_TOD_SEARCH = r"""(want) => {
  const s = document.querySelector('#ctl00_pageContentHolder_ddlTimeOfDay');
  const a = document.querySelector('#ancSchSearch');
  if (!s || !a) return null;
  let best = null;
  if (want === null) best = -1;
  else for (const o of s.options) { const v = parseInt(o.value, 10);
    if (v >= 0 && v <= want && (best === null || v > best)) best = v; }
  if (best === null) return 'none';
  const all = document.querySelector('#ancSchSelectAll');
  if (all) all.click();
  const r = document.querySelector('select[id$="lstResource"]');
  if (r) for (const o of r.options) o.selected = true;
  document.querySelectorAll('a[key=B_ADD_TO_CART]').forEach(x => x.setAttribute('data-wac-old', '1'));
  s.value = String(best); s.dispatchEvent(new Event('change', {bubbles: true}));
  a.click(); return best; }"""

JS_DIALOG = r"""(court) => {
  const want = new RegExp('Tennis court ' + court + '\\b', 'i');
  for (const b of document.querySelectorAll('input#btnContinue')) {
    const parent = b.closest('div.dialogParent'); if (!parent) continue;
    const dlg = parent.querySelector('div.dialogPopupRound'); if (!dlg) continue;
    const txt = dlg.innerText || '';
    if (/Booking Details/i.test(txt) && !/Loading\.\.\./.test(txt)) {
      if (!want.test(txt) || !/Date:/.test(txt)) return 'wrong: ' + txt.replace(/\s+/g, ' ').slice(0, 160);
      b.click(); return 'continued';
    }
  } return 'waiting'; }"""

# Participants table: one entry per data row, [name, relationship, ...] from the cells
# with text. Relationship is Main, Buddy or a family relation. Every row is returned.
# Assertion: at most 2 reservations per login per day; a member at 2 has no checkbox.
JS_PARTICIPANTS = r"""() => { const g = document.querySelector('table[id$="ctrlMemberBuddy_gridViewMembers"]');
  if (!g) return null;
  return Array.from(g.querySelectorAll('tr')).filter(tr => tr.querySelector('td') && !tr.querySelector('th'))
    .map(tr => Array.from(tr.querySelectorAll('td')).map(td => (td.innerText || '').replace(/\s+/g, ' ').trim())
      .filter(t => t)).filter(c => c.length >= 2); }"""


def family_from(cells: list[list[str]], me: str = "") -> list[str]:
    """Family member names from participant rows (relationship not Main or Buddy), minus `me`.
    Page order, no duplicates."""
    out = []
    for c in cells or []:
        name, rel = " ".join(c[0].split()), c[1].strip().lower()
        if not name or rel in ("main", "buddy", "") or name.lower() == (me or "").lower():
            continue
        if name not in out:
            out.append(name)
    return out


JS_FAMILY_ROWS = r"""() => { const out = [];
  for (const tr of document.querySelectorAll('tr')) {
    const cb = tr.querySelector('input[id*="chkMember" i]');
    const rd = tr.querySelector('input[id*="rdoHost" i]');
    if (!cb && !rd) continue;
    const txt = tr.innerText.replace(/\s+/g, ' ').trim();
    if (txt.length > 150) continue;
    out.push({t: txt, cb: cb ? {id: cb.id, dis: !!cb.disabled, chk: !!cb.checked} : null,
              rd: rd ? {id: rd.id, dis: !!rd.disabled, chk: !!rd.checked} : null});
  } return out; }"""

JS_SELECT_AND_COMMIT = r"""(ids) => {
  for (const id of ids.check) { const el = document.getElementById(id); if (el && !el.checked) el.click(); }
  const rd = document.getElementById(ids.host); if (rd && !rd.checked) rd.click();
  const b = document.querySelector('#ctl00_pageContentHolder_btnContinueCart');
  if (!b) return 'no commit button'; if (b.disabled) return 'commit disabled';
  b.click(); return 'clicked'; }"""

JS_FORCE_COMMIT = r"""(ids) => {
  for (const id of ids) { const el = document.getElementById(id); if (el) { try { el.checked = true; } catch (e) {} } }
  const b = document.querySelector('#ctl00_pageContentHolder_btnContinueCart');
  if (b && !b.disabled) { b.click(); return 'clicked'; }
  if (typeof __doPostBack === 'function') { __doPostBack('ctl00$pageContentHolder$btnContinueCart', ''); return 'postback'; }
  return 'no commit path'; }"""

JS_PAGE_MESSAGE = r"""() => { const out = [];
  for (const el of document.querySelectorAll('[class*="error" i], [id*="error" i], [id*="lblMessage" i], .validation-summary-errors')) {
    const t = (el.innerText || '').replace(/\s+/g, ' ').trim();
    if (t && t.length < 300 && !out.includes(t)) out.push(t);
    if (out.length >= 3) break;
  } return out.join(' | '); }"""

JS_REPORT_ROWS = r"""() => Array.from(document.querySelectorAll('a[id$=hlkScheduleName]')).map(a => {
  const tr = a.closest('tr'); return tr ? tr.innerText.replace(/\s+/g, ' ').trim() : ''; })"""

# Runs the report for [f, t] (m/d/Y); fam includes family members. Returns the
# performance.timeOrigin before the run. The report reloads in place, so window.__wacDone
# (set from the page's request manager) marks the end.
JS_REPORT_RUN = r"""([f, t, fam]) => {
  const a = document.querySelector('#ctl00_pageContentHolder_ctrlFromDate_txtDate');
  const b = document.querySelector('#ctl00_pageContentHolder_ctrlToDate_txtDate');
  const go = document.querySelector('#ctl00_pageContentHolder_btnShowReport');
  if (!a || !b || !go) return null;
  for (const [el, v] of [[a, f], [b, t]]) { el.value = v;
    el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }
  const sub = document.querySelector('select[id$="ddlIncludeSubMembers"]');
  if (sub) { sub.value = fam ? 'Yes' : 'No'; sub.dispatchEvent(new Event('change', {bubbles: true})); }
  const mod = document.querySelector('select[id$="lstModule"]');
  if (mod && Array.from(mod.options).some(o => o.value === 'SCH_Scheduler')) {
    mod.value = 'SCH_Scheduler'; mod.dispatchEvent(new Event('change', {bubbles: true})); }
  window.__wacDone = false;
  try { Sys.WebForms.PageRequestManager.getInstance().add_endRequest(() => { window.__wacDone = true; }); } catch (e) {}
  const origin = performance.timeOrigin;
  go.click(); return origin; }"""

JS_REPORT_TABLE = r"""() => Array.from(document.querySelectorAll('a[id$=hlkScheduleName]')).map(a => {
  const tr = a.closest('tr');
  return {href: a.getAttribute('href') || '', cells: tr ? Array.from(tr.children).map(td => td.innerText.replace(/\s+/g, ' ').trim()) : []}; })"""

REPORT_DATE_RE = re.compile(r"(\d{1,2}/\d{1,2}/\d{4})\s*;\s*(\d{1,2}:\d{2}\s*[AP]M)\s*to\s*(\d{1,2}:\d{2}\s*[AP]M)", re.I)
DETAIL_URL = BASE + "/Members/Scheduler/CurrentScheduleDetail.aspx?ScheduleGuid={guid}&sourcePage=ReservationReport"


def parse_report(rows: list[dict]) -> list[dict]:
    """Report rows {href, cells} to reservations {guid, service, date (m/d/Y), start, end (minutes),
    court (int or None), machine ('genie', 'regular' or None)}. One per guid, sorted by date, start."""
    out, seen = [], set()
    for r in rows or []:
        cells = r.get("cells") or []
        m = re.search(r"ScheduleGuid=([0-9a-f-]{36})", r.get("href") or "", re.I)
        d = REPORT_DATE_RE.search(" ".join(cells))
        if not m or not d or m.group(1).lower() in seen:
            continue
        seen.add(m.group(1).lower())
        text = " ".join(cells)
        cm = re.search(r"Tennis court (\d+|ten)\b", text, re.I)
        court = (10 if cm.group(1).lower() == "ten" else int(cm.group(1))) if cm else None
        machine = "genie" if re.search(r"genie", text, re.I) else ("regular" if re.search(r"ball m", text, re.I) else None)
        out.append({"guid": m.group(1).lower(), "service": cells[0] if cells else "", "date": d.group(1),
                    "start": clubtime.parse_time(d.group(2)), "end": clubtime.parse_time(d.group(3)),
                    "court": court, "machine": machine})
    return sorted(out, key=lambda x: (datetime.strptime(x["date"], "%m/%d/%Y"), x["start"]))


def detail_host(text: str) -> str:
    """Host name: first row under the detail page's "Member ... Member/Guest" header.
    "" if the table is missing or the name starts with "*"."""
    lines = text.replace("\xa0", " ").split("\n")
    for i, line in enumerate(lines):
        if line.strip().startswith("Member") and "Member/Guest" in line:
            for nxt in lines[i + 1:]:
                name = " ".join(nxt.split("\t")[0].split())
                if name:
                    return "" if name.startswith("*") else name
            break
    return ""


WELCOME_RE = re.compile(r"Welcome,\s*(.+?)\s*\(\s*([A-Za-z0-9-]+)\s*\)")


def court_label(court: int) -> str:
    return COURT_WORDS.get(court, str(court))


def court_from(resource: str, row: str) -> int | None:
    if resource in RESOURCE_TO_COURT:
        return RESOURCE_TO_COURT[resource]
    m = re.search(r"Tennis court (\d+|ten)\b", row, re.I)
    if not m:
        return None
    return 10 if m.group(1).lower() == "ten" else int(m.group(1))


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def row_matches(row_text: str, name: str) -> bool:
    """True if the row text starts with name (case and spacing ignored) and the next character
    is not alphanumeric: "Pat Lee" matches "Pat Lee Main" but not "Pat Leeds"."""
    t = " ".join((row_text or "").split()).lower()
    n = " ".join((name or "").split()).lower()
    if not t.startswith(n):
        return False
    rest = t[len(n):]
    return not rest or not rest[0].isalnum()


def match_rows(rows: list[dict], host: str, partners: list[str]) -> dict:
    """{host: row with radio or None, partners: {name: row with checkbox or None}}."""
    host_row = next((r for r in rows if r.get("rd") and row_matches(r["t"], host)), None)
    found = {}
    for p in partners:
        found[p] = next((r for r in rows if r.get("cb") and row_matches(r["t"], p)), None)
    return {"host": host_row, "partners": found}


def rows_enabled(m: dict) -> bool:
    h = m["host"]
    if not (h and h["cb"] and not h["cb"]["dis"] and h["rd"] and not h["rd"]["dis"]):
        return False
    return all(r and r["cb"] and not r["cb"]["dis"] for r in m["partners"].values())


def has_date(text: str, mdy: str) -> bool:
    """True if text contains mdy (m/d/Y, leading zeros optional) not preceded by a digit or
    slash and not followed by a digit ('1/5/2027' is not in '11/5/2027')."""
    return any(re.search(r"(?<![\d/])" + re.escape(f) + r"(?!\d)", text) for f in clubtime.date_forms(mdy))


def report_has(rows: list[str], slot: Slot) -> bool:
    want_time = f"{clubtime.fmt_time(slot.start)} to {clubtime.fmt_time(slot.end)}"
    labels = {f"tennis court {slot.court}", f"tennis court {court_label(slot.court)}"}
    for r in rows:
        r = (r or "").replace("\xa0", " ")
        low = r.lower()
        if has_date(r, slot.date) and want_time in r and any(re.search(re.escape(x) + r"\b", low) for x in labels):
            return True
    return False


def sweep_profiles(max_age_hours: float = 24.0) -> int:
    """Delete dirs under home/profiles not modified for max_age_hours. Returns the count removed."""
    import shutil
    root = paths.home() / "profiles"
    if not root.exists():
        return 0
    cutoff = time.time() - max_age_hours * 3600
    n = 0
    for d in root.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        except OSError:
            pass
    return n
