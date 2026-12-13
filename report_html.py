"""output/rapor.html: tek dosyalık, dış bağımlılıksız (CSS ve JS içinde) HTML rapor.

İçerik: özet kartları, gidiş takvimi (ısı haritası), rota başına en iyi ve sıralanabilir /
süzülebilir kombinasyon tablosu. Görünüm ayarları report.setup(cfg) ile gelir.
"""

import json
from html import escape

import report as R

MAX_ROWS = 5000  # tabloya en iyi bu kadar kombinasyon girer (hepsi _tum.csv'de)


def _e(x):
    return escape(str(x), quote=True)


def _amount(x, rate2=None):
    """'193 €' ve varsa küçük '10.724 TL'."""
    txt = f"{R.amt(x)} {R.SYM}"
    second = R.fmt2(x, rate2) if R.CUR2 and rate2 else ""
    return txt, (f"{second} {R.CUR2}" if second else "")


# ── Kartlar ──

def _combo_card(label, c, rate2):
    if c is None:
        return f'<div class="card"><div class="label">{_e(label)}</div><div class="big">—</div>' \
               '<div class="sub">geçerli kombinasyon yok</div></div>'
    o, r = c["out"], c["ret"]
    big, second = _amount(c["total"], rate2)
    tags = []
    if R.SHOW_ROUTE:
        tags.append(f"rota {c['route']}")
    if R.SHOW_FIT:
        tags.append(f"uyum {c['fit']}")
    lines = [
        f"{R.land(o)} → {R.back(r)}" + (f" · {' · '.join(tags)}" if tags else ""),
        f"{R.tr_date(o['date']).strip()} → {R.tr_date(r['date']).strip()} · {R.nights_long(c)}",
        f"{o['airline']} {R.times(o)} · {r['airline']} {R.times(r)}",
    ]
    return (f'<div class="card"><div class="label">{_e(label)}</div>'
            f'<div class="big">{_e(big)}</div>'
            + (f'<div class="second">{_e(second)}</div>' if second else "")
            + "".join(f'<div class="sub">{_e(x)}</div>' for x in lines) + "</div>")


def _diff_card(change, prev_best, prev_scan):
    if prev_scan is None:
        big, cls, sub = "—", "", "önceki tarama yok"
    elif prev_best is None or change is None:
        big, cls, sub = "—", "", f"önceki taramada ({prev_scan[:10]}) kombinasyon yok"
    else:
        big = f"{R.signed(change)} {R.SYM}"
        cls = "good" if change < 0 else "bad" if change > 0 else ""
        sub = f"önceki en iyi ({prev_scan[:10]}): {R.amt(prev_best['total'])} {R.SYM}"
    return (f'<div class="card"><div class="label">Dünden fark (en iyi)</div>'
            f'<div class="big {cls}">{_e(big)}</div><div class="sub">{_e(sub)}</div></div>')


# ── Gidiş takvimi (ısı haritası) ──

def _heat(p, lo, hi):
    """Ucuz = yeşil, pahalı = kırmızı."""
    t = 0 if hi == lo else (p - lo) / (hi - lo)
    return f"hsl({round(130 - 130 * t)}, 65%, 78%)"


def _calendar(cal):
    dates, rows = cal
    prices = [p for _, ps, _ in rows for p in ps if p is not None]
    if not prices:
        return "<p class='muted'>Gidiş verisi yok.</p>"
    lo, hi = min(prices), max(prices)
    head = "".join(f"<th>{_e(R.tr_date(d).strip())}</th>" for d in dates)
    body = []
    for label, ps, low in rows:
        cells = []
        for p in ps:
            if p is None:
                cells.append('<td class="none">-</td>')
            else:
                cls = ' class="low"' if p == low else ""
                cells.append(f'<td{cls} style="background:{_heat(p, lo, hi)}">{_e(R.amt(p))}</td>')
        low_txt = "-" if low is None else R.amt(low)
        body.append(f"<tr><th>{_e(label)}</th>{''.join(cells)}<td class='rowlow'>{_e(low_txt)}</td></tr>")
    return (f'<div class="wrap"><table class="heat"><thead><tr><th>iniş</th>{head}<th>en ucuz</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>'
            f'<p class="muted">Hücre = o gün o havalimanına en ucuz bilet ({_e(R.SYM)}). '
            "Yeşil ucuz, kırmızı pahalı; çerçeveli = satırın en ucuzu.</p>")


# ── Rota başına en iyi ──

def _routes(routes, rate2):
    head = ["rota", "iniş", "gidiş", "dönüş", "gece", f"toplam {R.SYM}"] + ([R.CUR2] if R.CUR2 else []) \
        + (["uyum"] if R.SHOW_FIT else []) + ["notlar"]
    body = []
    for label, desc, c in routes:
        name = f"<b>{_e(label)}</b> <span class='muted'>{_e(desc)}</span>"
        if c is None:
            body.append(f"<tr><td>{name}</td><td colspan='{len(head) - 1}' class='muted'>kombinasyon yok</td></tr>")
            continue
        o, r = c["out"], c["ret"]
        cells = [
            name, _e(R.land(o)),
            _e(f"{R.tr_date(o['date']).strip()} {R.times(o)} {o['airline']}"),
            _e(f"{R.back(r)} {R.tr_date(r['date']).strip()} {R.times(r)} {r['airline']}"),
            _e(R.nights_txt(c)), f"<b>{_e(R.amt(c['total']))}</b>",
        ]
        if R.CUR2:
            cells.append(_e(R.fmt2(c["total"], rate2)))
        if R.SHOW_FIT:
            cells.append(_e(c["fit"]))
        cells.append(_e(", ".join(c["notes"])))
        body.append("<tr>" + "".join(f"<td>{x}</td>" for x in cells) + "</tr>")
    return (f'<div class="wrap"><table><thead><tr>{"".join(f"<th>{_e(h)}</th>" for h in head)}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


# ── Kombinasyon tablosu (veri JSON olarak, tabloyu JS kurar) ──

def _columns():
    """(kimlik, başlık, tür, süzgeç seçimi var mı)"""
    c = [("rank", "#", "num", False)]
    if R.SHOW_ROUTE:
        c.append(("route", "rota", "text", True))
    c += [
        ("land", "iniş", "text", True), ("odate", "gidiş tarihi", "text", False), ("otime", "saat", "text", False),
        ("oair", "havayolu", "text", False), ("ovia", "aktarma", "text", False),
        ("back", "dönüş", "text", True), ("rdate", "dönüş tarihi", "text", False), ("rtime", "saat", "text", False),
        ("rair", "havayolu", "text", False), ("rvia", "aktarma", "text", False),
        ("nights", "gece", "num", False), ("oprice", f"gidiş {R.SYM}", "num", False),
        ("rprice", f"dönüş {R.SYM}", "num", False), ("transfer", f"transfer {R.SYM}", "num", False),
    ]
    if R.SHOW_EXTRA:
        c.append(("extra", f"ek uçuş {R.SYM}", "num", False))
    c.append(("total", f"toplam {R.SYM}", "num", False))
    if R.CUR2:
        c.append(("total2", f"toplam {R.CUR2}", "num", False))
    c.append(("diff", f"dünden {R.SYM}", "num", False))
    if R.SHOW_FIT:
        c.append(("fit", "uyum", "text", True))
    c.append(("notes", "notlar", "text", False))
    return c


def _cells(rank, c, rate2):
    """Hücre: değer ya da [sıralama anahtarı, görünen metin]."""
    o, r = c["out"], c["ret"]
    diff = c.get("diff", "")
    v = {
        "rank": rank, "route": c["route"], "land": R.land(o),
        "odate": [o["date"], R.tr_date(o["date"]).strip()], "otime": R.times(o), "oair": o["airline"], "ovia": R.via(o),
        "back": R.back(r), "rdate": [r["date"], R.tr_date(r["date"]).strip()], "rtime": R.times(r),
        "rair": r["airline"], "rvia": R.via(r),
        "nights": [c["actual_nights"], R.nights_txt(c)],
        "oprice": o["price"], "rprice": r["price"], "transfer": c["transfer"], "extra": c["extra"], "total": c["total"],
        "total2": R.to_cur2(c["total"], rate2),
        "diff": [None if diff in ("", None) else diff, R.fmt_diff(c)],
        "fit": c["fit"], "notes": ", ".join(c["notes"]),
    }
    return [v[k] for k, *_ in _columns()]


def write_html(path, *, scanned_at, stats, fx_text, head, cheap_txt, best, cheapest, change, prev_best, prev_scan,
               combos, routes, cal, warnings, rate2, per_pair):
    cols = _columns()
    data = {
        "cols": [{"id": k, "label": lb, "type": t, "filter": f} for k, lb, t, f in cols],
        "rows": [_cells(i, c, rate2) for i, c in enumerate(combos[:MAX_ROWS], 1)],
        "total": len(combos), "perPair": per_pair,
        "pairCols": [i for i, (k, *_) in enumerate(cols) if k in ("land", "back")],
    }
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    cards = [_combo_card("Bugün en iyi", best, rate2)]
    if R.SHOW_FIT:
        cards.append(_combo_card("Cezasız en ucuz", cheapest, rate2))
    cards.append(_diff_card(change, prev_best, prev_scan))

    when = scanned_at.replace("T", " ")[:16]
    meta = [f"Tarama: {when}", stats] + ([fx_text] if fx_text else [])
    sections = [
        f"<section><h2>Gidiş takvimi</h2>{_calendar(cal)}</section>",
    ]
    if routes:
        sections.append(f"<section><h2>Rota başına en iyi</h2>{_routes(routes, rate2)}</section>")
    shown = min(len(combos), MAX_ROWS)
    cap = (f" Tabloda puana göre en iyi {shown}; hepsi _tum.csv'de." if len(combos) > MAX_ROWS else "")
    sections.append(
        "<section><h2>Kombinasyonlar</h2>"
        "<div class='filters'>"
        "<input id='q' type='search' placeholder='Ara: havayolu, tarih, not…'>"
        "<span id='selects'></span>"
        f"<label>en fazla {_e(R.SYM)} <input id='maxTotal' type='number' min='0' step='1'></label>"
        "<label>gece <input id='minN' type='number' min='0' step='1'> – <input id='maxN' type='number' min='0' step='1'></label>"
        f"<label><input id='pair' type='checkbox'> aynı iniş+dönüş çifti en fazla {per_pair} kez</label>"
        "<button id='reset' type='button'>Temizle</button>"
        "</div>"
        f"<p class='muted'><span id='count'></span>{_e(cap)} Başlığa tıkla: sırala. Gece süzgeci fiili geceye göre.</p>"
        "<div class='wrap tall'><table id='combos'><thead></thead><tbody></tbody></table></div>"
        "<p><button id='more' type='button'>Daha fazla göster</button></p></section>"
    )
    notes = warnings + R.footer_notes()
    warn_html = "".join(f"<li class='{'warn' if i < len(warnings) else 'muted'}'>{_e(w)}</li>"
                        for i, w in enumerate(notes))

    page = f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Uçuş takip · {_e(when)}</title>
<style>{CSS}</style>
</head>
<body>
<header><h1>Uçuş takip</h1><p class="muted">{" · ".join(_e(m) for m in meta)}</p>
<p class="headline">{_e(head)}</p>{f'<p class="muted">{_e(cheap_txt)}</p>' if cheap_txt else ""}</header>
<div class="cards">{"".join(cards)}</div>
{"".join(sections)}
<section><h2>Notlar</h2><ul>{warn_html}</ul></section>
<script type="application/json" id="data">{blob}</script>
<script>{JS}</script>
</body>
</html>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")


CSS = """
:root{--bg:#f5f6f8;--fg:#1c2230;--muted:#667085;--card:#fff;--line:#e3e6eb;--accent:#2563eb;--good:#15803d;--bad:#b42318;--head:#f0f2f5}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--fg:#e5e7eb;--muted:#9aa3b2;--card:#171a21;--line:#2a2f3a;--accent:#60a5fa;--good:#4ade80;--bad:#f87171;--head:#1e222b}}
*{box-sizing:border-box}
body{margin:0;padding:24px clamp(12px,3vw,32px);background:var(--bg);color:var(--fg);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:0 0 10px}
.muted{color:var(--muted)}.headline{font-weight:600;margin:8px 0 2px}
header p{margin:2px 0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-top:18px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.card .label{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.05em}
.card .big{font-size:30px;font-weight:700;margin:2px 0;font-variant-numeric:tabular-nums}
.card .second{color:var(--muted);margin-bottom:4px}.card .sub{font-size:13px}
.good{color:var(--good)}.bad{color:var(--bad)}.strong{font-weight:600}
section{margin-top:28px}
.wrap{overflow:auto;border:1px solid var(--line);border-radius:12px;background:var(--card)}
.wrap.tall{max-height:75vh}
table{border-collapse:collapse;width:100%}
th,td{padding:6px 9px;border-bottom:1px solid var(--line);white-space:nowrap;text-align:left}
thead th{position:sticky;top:0;background:var(--head);font-weight:600;z-index:1}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
#combos thead th{cursor:pointer;user-select:none}
#combos thead th[data-dir]::after{content:attr(data-dir);margin-left:4px;color:var(--accent)}
#combos tbody tr:hover{background:var(--head)}
.heat td{text-align:right;color:#16181d;font-variant-numeric:tabular-nums}
.heat td.none{background:transparent;color:var(--muted);text-align:center}
.heat td.low{font-weight:700;outline:2px solid #16181d;outline-offset:-2px}
.heat td.rowlow{color:var(--fg);font-weight:600;background:transparent}
.filters{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin-bottom:6px}
.filters input,.filters select,button{font:inherit;color:var(--fg);background:var(--card);border:1px solid var(--line);border-radius:8px;padding:5px 8px}
.filters input[type=number]{width:80px}.filters input[type=search]{width:240px}
button{cursor:pointer}button:hover{border-color:var(--accent)}
li.warn{color:var(--bad)}
"""

JS = r"""
(function(){
const D = JSON.parse(document.getElementById('data').textContent);
const cols = D.cols, $ = id => document.getElementById(id);
const key = c => Array.isArray(c) ? c[0] : c;
const show = c => { const v = Array.isArray(c) ? c[1] : c; return v === null || v === undefined ? '' : String(v); };
const idx = Object.fromEntries(cols.map((c, i) => [c.id, i]));
const rows = D.rows.map(r => ({r, text: r.map(show).join(' ').toLocaleLowerCase('tr')}));
let sortCol = 0, sortDir = 1, limit = 100;

const selects = {};
cols.forEach((c, i) => {
  if (!c.filter) return;
  const vals = [...new Set(D.rows.map(r => show(r[i])))].filter(v => v !== '').sort((a, b) => a.localeCompare(b, 'tr'));
  const s = document.createElement('select');
  s.innerHTML = `<option value="">${c.label}: hepsi</option>` +
    vals.map(v => `<option>${v.replace(/&/g, '&amp;').replace(/</g, '&lt;')}</option>`).join('');
  s.onchange = () => { limit = 100; render(); };
  selects[i] = s; $('selects').appendChild(s);
});

const thead = document.querySelector('#combos thead');
thead.innerHTML = '<tr>' + cols.map((c, i) => `<th data-i="${i}" class="${c.type === 'num' ? 'num' : ''}"></th>`).join('') + '</tr>';
thead.querySelectorAll('th').forEach(th => {
  th.textContent = cols[th.dataset.i].label;
  th.onclick = () => { const i = +th.dataset.i; sortDir = (sortCol === i) ? -sortDir : 1; sortCol = i; render(); };
});

function cmp(a, b) {
  const x = key(a.r[sortCol]), y = key(b.r[sortCol]);
  if (x === y) return a.r[0] - b.r[0];
  if (x === null || x === '' || x === undefined) return 1;   // boşlar hep sonda
  if (y === null || y === '' || y === undefined) return -1;
  return (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'tr')) * sortDir;
}

function filtered() {
  const q = $('q').value.trim().toLocaleLowerCase('tr');
  const maxT = parseFloat($('maxTotal').value), minN = parseInt($('minN').value), maxN = parseInt($('maxN').value);
  let out = rows.filter(x =>
    (!q || q.split(/\s+/).every(w => x.text.includes(w))) &&
    Object.entries(selects).every(([i, s]) => !s.value || show(x.r[i]) === s.value) &&
    (isNaN(maxT) || x.r[idx.total] <= maxT) &&
    (isNaN(minN) || key(x.r[idx.nights]) >= minN) &&
    (isNaN(maxN) || key(x.r[idx.nights]) <= maxN));
  if ($('pair').checked) {           // puan sırasıyla, aynı çiftten en fazla perPair
    const seen = {};
    out = out.filter(x => { const k = D.pairCols.map(i => show(x.r[i])).join('|');
      seen[k] = (seen[k] || 0) + 1; return seen[k] <= D.perPair; });
  }
  return out.sort(cmp);
}

function render() {
  const list = filtered();
  const body = document.querySelector('#combos tbody');
  const html = [];
  for (const x of list.slice(0, limit)) {
    html.push('<tr>' + x.r.map((c, i) => {
      const cl = [];
      if (cols[i].type === 'num') cl.push('num');
      if (cols[i].id === 'total') cl.push('strong');
      if (cols[i].id === 'diff' && typeof key(c) === 'number' && key(c) !== 0) cl.push(key(c) < 0 ? 'good' : 'bad');
      return `<td class="${cl.join(' ')}">${show(c).replace(/&/g, '&amp;').replace(/</g, '&lt;')}</td>`;
    }).join('') + '</tr>');
  }
  body.innerHTML = html.join('');
  thead.querySelectorAll('th').forEach(th => {
    if (+th.dataset.i === sortCol) th.dataset.dir = sortDir > 0 ? '▲' : '▼'; else delete th.dataset.dir; });
  $('count').textContent = `${D.rows.length} kombinasyondan ${list.length} eşleşti; ${Math.min(limit, list.length)} gösteriliyor.`;
  $('more').style.display = list.length > limit ? '' : 'none';
}

['q', 'maxTotal', 'minN', 'maxN', 'pair'].forEach(id => $(id).addEventListener('input', () => { limit = 100; render(); }));
$('more').onclick = () => { limit += 200; render(); };
$('reset').onclick = () => {
  ['q', 'maxTotal', 'minN', 'maxN'].forEach(id => $(id).value = ''); $('pair').checked = false;
  Object.values(selects).forEach(s => s.value = ''); sortCol = 0; sortDir = 1; limit = 100; render(); };
render();
})();
"""
