"""Gera a página de produtos Virais Natal a partir da aba de requests."""
import json
import os
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from datetime import datetime, timezone, timedelta

from google.oauth2 import service_account
from googleapiclient.discovery import build

SPREADSHEET_ID = "1ipuukzdhcKtTgqrK5MowmRXculVbYnLBSy1ULQEOZjY"
SHEET_NAME = "Requests Produtos Virais"
RANGE_NAME = f"'{SHEET_NAME}'!A2:L"
OUTPUT_FILE = "virais-natal.html"
BRT = timezone(timedelta(hours=-3))
SHEET_ERRORS = {"#N/A", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#NULL!", "#ERROR!", "#SPILL!", "#CALC!"}


def get_service():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw:
        raise RuntimeError("Secret GOOGLE_SERVICE_ACCOUNT_JSON não encontrado.")
    info = json.loads(raw)
    credentials = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"]
    )
    return build("sheets", "v4", credentials=credentials)


def fetch_rows(service):
    response = service.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range=RANGE_NAME,
        valueRenderOption="FORMATTED_VALUE",
    ).execute()
    return response.get("values", [])


def normalize(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text).strip().casefold()


def safe_get(row, index):
    if index < 0 or index >= len(row):
        return ""
    value = str(row[index] or "").strip()
    return "" if value.upper() in SHEET_ERRORS else value


def valid_url(value):
    try:
        parts = urlsplit(value.strip())
        return parts.scheme.lower() in {"http", "https"} and bool(parts.netloc) and not any(
            char.isspace() for char in parts.netloc
        )
    except ValueError:
        return False


def format_price(value):
    raw = str(value or "").strip()
    if not raw:
        return ""
    numeric = raw.replace("R$", "").replace("$", "").replace(" ", "")
    if "," in numeric and "." in numeric:
        if numeric.rfind(",") > numeric.rfind("."):
            numeric = numeric.replace(".", "").replace(",", ".")
        else:
            numeric = numeric.replace(",", "")
    else:
        if "," in numeric:
            numeric = numeric.replace(",", ".")
        elif "." in numeric and len(numeric.rsplit(".", 1)[-1]) == 3:
            numeric = numeric.replace(".", "")
    try:
        amount = Decimal(numeric)
    except InvalidOperation:
        return raw
    formatted = f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def parse_rows(rows):
    if not rows:
        return []
    headers = [normalize(value) for value in rows[0]]

    def first_index(name):
        try:
            return headers.index(normalize(name))
        except ValueError:
            return -1

    category_i = first_index("Categoria")
    type_i = first_index("Tipo")
    product_i = first_index("Produto")
    price_from_i = first_index("Preço De")
    price_to_i = first_index("Preço Por")
    link_indices = [i for i, value in enumerate(headers) if value == normalize("Link do Item")]
    required = {
        "Categoria": category_i,
        "Tipo": type_i,
        "Produto": product_i,
        "Link do Item": link_indices,
    }
    missing = [name for name, index in required.items() if index == -1 or index == []]
    if missing:
        raise ValueError(f"Cabeçalhos ausentes na aba '{SHEET_NAME}': {', '.join(missing)}")

    items = []
    incomplete = 0
    for row in rows[1:]:
        if normalize(safe_get(row, type_i)) != normalize("Virais Natal"):
            continue
        category = safe_get(row, category_i)
        product = safe_get(row, product_i)
        link = next((safe_get(row, i) for i in link_indices if valid_url(safe_get(row, i))), "")
        if not category or not product or not link:
            incomplete += 1
            continue
        price_from = safe_get(row, price_from_i)
        price_to = safe_get(row, price_to_i)
        items.append({
            "categoria": category,
            "produto": product,
            "url": link,
            "preco_de": format_price(price_from),
            "preco_por": format_price(price_to),
        })
    items.sort(key=lambda item: (normalize(item["categoria"]), normalize(item["produto"])))
    print(f"[Virais Natal] linhas_lidas={len(rows) - 1} incompletos={incomplete} publicados={len(items)}")
    return items


def build_html(items):
    items_json = json.dumps(items, ensure_ascii=False).replace("<", "\\u003c")
    updated = datetime.now(timezone.utc).astimezone(BRT).strftime("%d/%m/%Y %H:%M")
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Virais para o Natal — Afiliados Mercado Livre</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Montserrat:wght@400;600;700;800;900&display=swap" rel="stylesheet">
<style>
:root{{
  --green:#174734;--green-light:#245C43;--red:#B53643;--gold:#E3B341;
  --cream:#F6F2E8;--paper:#FFFEF9;--text:#23352B;--muted:#66736B;--border:#DED9CD;
}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--cream);color:var(--text);font-family:Montserrat,Arial,sans-serif}}
.hdr{{position:sticky;top:0;z-index:10;display:flex;align-items:center;justify-content:space-between;gap:18px;padding:10px 24px;background:var(--green);border-bottom:1px solid #2C6549}}
.brand{{display:flex;align-items:center;gap:10px;text-decoration:none;white-space:nowrap}}
.brand-pill{{padding:7px 14px;border-radius:30px;background:var(--gold);color:var(--green);font-size:12px;font-weight:900}}
.brand-sub,.updated{{color:#EAF2EC;font-size:10px;font-weight:700;letter-spacing:.06em;text-transform:uppercase}}
.nav{{display:flex;align-items:center;gap:6px;flex-wrap:wrap}}
.nav a{{padding:7px 10px;border:1px solid rgba(255,255,255,.35);border-radius:30px;color:#F2F6F2;text-decoration:none;font-size:11px;font-weight:700;white-space:nowrap}}
.nav a:hover,.nav a.active{{background:var(--gold);border-color:var(--gold);color:var(--green)}}
.nav a.natal-link{{background:var(--red);border-color:var(--red);color:#fff}}
.nav a.active.natal-link{{background:var(--gold);border-color:var(--gold);color:var(--green)}}
.hero{{padding:38px 24px 34px;background:linear-gradient(135deg,var(--green) 0%,var(--green-light) 100%);color:#fff}}
.hero-inner{{max-width:1120px;margin:auto;display:flex;align-items:center;justify-content:space-between;gap:24px;flex-wrap:wrap}}
.eyebrow{{margin-bottom:10px;color:#F2C75C;font-size:11px;font-weight:900;text-transform:uppercase;letter-spacing:.15em}}
h1{{margin:0;font-size:clamp(30px,5vw,48px);line-height:1.05;font-weight:900;letter-spacing:-.04em}}
h1 span{{color:#F2C75C}}
.hero p{{max-width:680px;margin:10px 0 0;color:rgba(255,255,255,.8);font-size:14px;font-weight:600;line-height:1.6}}
.stats{{display:flex;gap:10px;flex-wrap:wrap}}
.stat{{min-width:115px;padding:12px 16px;border:1px solid rgba(227,179,65,.45);border-radius:14px;background:rgba(255,255,255,.09);text-align:center}}
.stat strong{{display:block;color:#F2C75C;font-size:22px;font-weight:900}}
.stat span{{color:#EEF3EE;font-size:10px;font-weight:800;text-transform:uppercase;letter-spacing:.07em}}
.toolbar{{position:sticky;top:64px;z-index:8;padding:12px 24px;background:#FBF9F2;border-bottom:1px solid var(--border)}}
.toolbar-inner{{max-width:1120px;margin:auto;display:flex;align-items:center;gap:12px;flex-wrap:wrap}}
.count{{color:var(--muted);font-size:13px;font-weight:700}}
select,input{{padding:10px 15px;border:1px solid #D7DCCE;border-radius:30px;background:var(--paper);color:var(--text);font:600 13px Montserrat,Arial,sans-serif;outline:none}}
select:focus,input:focus{{border-color:var(--green-light)}}
select{{min-width:210px}}
input{{margin-left:auto;width:min(320px,100%)}}
input::placeholder{{color:#7C877F}}
.list{{max-width:1120px;margin:24px auto;padding:0 24px 28px;display:flex;flex-direction:column;gap:14px}}
.category-section{{overflow:hidden;border:1px solid var(--border);border-radius:16px;background:var(--paper)}}
.category-summary{{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:16px 18px;background:#EAF0E8;cursor:pointer;list-style:none}}
.category-summary::-webkit-details-marker{{display:none}}
.category-summary:hover{{background:#DEE9DC}}
.category-heading{{display:flex;align-items:center;gap:10px;min-width:0;font-size:15px;font-weight:900}}
.category-dot{{width:9px;height:9px;flex:none;border-radius:50%;background:var(--red);box-shadow:0 0 12px rgba(181,54,67,.25)}}
.category-meta{{display:flex;align-items:center;gap:10px}}
.category-count{{color:var(--muted);font-size:11px;font-weight:700;white-space:nowrap}}
.chevron{{color:var(--red);font-size:17px;transition:transform .18s}}
.category-section[open] .chevron{{transform:rotate(180deg)}}
.grid{{padding:14px;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:14px}}
.card{{display:flex;flex-direction:column;gap:14px;padding:18px;border:1px solid var(--border);border-radius:16px;background:linear-gradient(155deg,#FFFEF9 0%,#F7F3E8 100%);box-shadow:0 8px 22px rgba(31,60,43,.08)}}
.card-top{{display:flex;align-items:center;justify-content:space-between;gap:8px}}
.category-pill{{max-width:80%;padding:6px 10px;border-radius:30px;background:var(--green);color:#FFF9EA;font-size:10px;font-weight:900;line-height:1.35;text-transform:uppercase;letter-spacing:.04em}}
.selected-pill{{padding:6px 10px;border-radius:30px;background:#F8E7E8;color:#A22E3C;font-size:9px;font-weight:900;text-transform:uppercase;white-space:nowrap}}
.product{{margin:0;font-size:17px;line-height:1.45;font-weight:800;overflow-wrap:anywhere}}
.prices{{display:flex;align-items:flex-end;gap:18px;padding:12px 14px;border:1px solid var(--border);border-radius:12px;background:#F5F1E6}}
.price{{display:flex;flex-direction:column;gap:4px}}
.price-label{{color:var(--muted);font-size:9px;font-weight:800;text-transform:uppercase;letter-spacing:.08em}}
.price-value{{color:#788079;font-size:13px;font-weight:700;text-decoration:line-through}}
.price-value.sale{{color:var(--red);font-size:21px;font-weight:900;text-decoration:none}}
.link{{margin-top:auto;display:block;padding:12px 16px;border-radius:30px;background:var(--green);color:#F2C75C;text-align:center;text-decoration:none;font-size:13px;font-weight:900}}
.link:hover{{background:var(--green-light)}}
.empty{{padding:54px 20px;border:1px dashed #D7DCCE;border-radius:16px;color:var(--muted);text-align:center;font-weight:700}}
.footer{{padding:10px 24px 30px;color:#66736B;text-align:center;font-size:11px;font-weight:600}}
@media(max-width:760px){{
  .hdr{{flex-wrap:wrap;padding:10px 16px}}
  .toolbar{{top:108px}}
  .nav{{order:3;width:100%;overflow-x:auto;flex-wrap:nowrap;padding-bottom:4px}}
  .updated{{margin-left:auto}}
  .hero,.toolbar{{padding-left:16px;padding-right:16px}}
  .list{{padding-left:16px;padding-right:16px}}
  .grid{{padding:10px;grid-template-columns:1fr}}
  input{{margin-left:0;width:100%}}
}}
</style>
</head>
<body>
<header class="hdr">
  <a class="brand" href="index.html"><span class="brand-pill">VIRAIS NATAL</span><span class="brand-sub">Afiliados Mercado Livre</span></a>
  <nav class="nav">
    <a href="index.html">Cupons</a>
    <a href="ganhos-extras.html">Ganhos Extras</a>
    <a href="cupons-extras.html">Cupons Extras</a>
    <a href="ofertas-diarias.html">Ofertas de hoje</a>
    <a class="active natal-link" href="virais-natal.html">🎄 Virais para Natal</a>
  </nav>
  <span class="updated">Atualizado em {updated}</span>
</header>
<section class="hero">
  <div class="hero-inner">
    <div><div class="eyebrow">Seleção especial de Natal</div><h1>Produtos virais<br><span>para o Natal</span></h1><p>Uma seleção comercial de produtos virais organizada por categoria, com acesso direto às páginas dos produtos.</p></div>
    <div class="stats"><div class="stat"><strong id="item-count">0</strong><span>produtos</span></div><div class="stat"><strong id="category-count">0</strong><span>categorias</span></div></div>
  </div>
</section>
<section class="toolbar"><div class="toolbar-inner">
  <span class="count"><strong id="visible-count">0</strong> produtos selecionados</span>
  <select id="category"><option value="">Todas as categorias</option></select>
  <input id="search" type="search" placeholder="Buscar produto ou categoria…" aria-label="Buscar produto ou categoria">
</div></section>
<main class="list" id="list"></main>
<footer class="footer">Seleção Comercial de Produtos Virais · Verifique preço e disponibilidade na página do produto.</footer>
<script>
const ITEMS = {items_json};
const categorySelect=document.getElementById('category');
const rank={{fashion:0,moda:0,beauty:1,beleza:1,he:2,eletrodomesticos:2,'moveis&decoracao':2,tech:3,tecnologia:3,'f&h':4,'alimentos&bebidas':4,'c&i':5,'casa&construcao':5,'t&b':6,'brinquedos&bebes':6,health:7,saude:7,vpa:8,acessoriosparaveiculos:8,sports:9,esportes:9,cpg:10,cpgbensdeconsumo:10,entertainment:11,entretenimento:11,pets:12,petshop:12}};
function key(value){{return String(value||'').normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLocaleLowerCase('pt-BR').replace(/[^a-z0-9&]/g,'')}}
function compareCategories(a,b){{return (rank[key(a)]??99)-(rank[key(b)]??99)||a.localeCompare(b,'pt-BR')}}
function esc(value){{return String(value??'').replace(/[&<>"']/g,char=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[char]))}}
function safeUrl(value){{try{{const url=new URL(String(value||''));return ['http:','https:'].includes(url.protocol)?url.href:''}}catch{{return ''}}}}
function render(){{
  const selected=categorySelect.value;
  const query=document.getElementById('search').value.trim().toLocaleLowerCase('pt-BR');
  const filtered=ITEMS.filter(item=>(!selected||item.categoria===selected)&&(!query||(item.produto+' '+item.categoria).toLocaleLowerCase('pt-BR').includes(query)));
  const categories=[...new Set(ITEMS.map(item=>item.categoria))].sort(compareCategories);
  document.getElementById('item-count').textContent=ITEMS.length;
  document.getElementById('category-count').textContent=categories.length;
  document.getElementById('visible-count').textContent=filtered.length;
  if(categorySelect.options.length===1)for(const name of categories){{const option=document.createElement('option');option.value=name;option.textContent=name;categorySelect.appendChild(option)}}
  const groups=new Map();
  for(const item of filtered){{if(!groups.has(item.categoria))groups.set(item.categoria,[]);groups.get(item.categoria).push(item)}}
  const list=document.getElementById('list');
  if(!filtered.length){{list.innerHTML='<div class="empty">Nenhum produto viral completo encontrado.</div>';return}}
  list.innerHTML=[...groups.entries()].sort(([a],[b])=>compareCategories(a,b)).map(([name,items])=>{{
    const cards=items.map(item=>{{
      const url=safeUrl(item.url);
      const prices=item.preco_de&&item.preco_por?'<div class="prices"><div class="price"><span class="price-label">De</span><span class="price-value">'+esc(item.preco_de)+'</span></div><div class="price"><span class="price-label">Por</span><span class="price-value sale">'+esc(item.preco_por)+'</span></div></div>':'';
      return '<article class="card"><div class="card-top"><span class="category-pill">'+esc(item.categoria)+'</span><span class="selected-pill">Natal</span></div><h2 class="product">'+esc(item.produto)+'</h2>'+prices+'<a class="link" href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">Ver produto no Mercado Livre</a></article>';
    }}).join('');
    const open=!selected||name===selected?' open':'';
    return '<details class="category-section"'+open+'><summary class="category-summary"><span class="category-heading"><span class="category-dot"></span>'+esc(name)+'</span><span class="category-meta"><span class="category-count">'+items.length+' produtos</span><span class="chevron" aria-hidden="true">⌄</span></span></summary><div class="grid">'+cards+'</div></details>';
  }}).join('');
}}
categorySelect.addEventListener('change',render);
document.getElementById('search').addEventListener('input',render);
render();
</script>
</body>
</html>"""


def main():
    items = parse_rows(fetch_rows(get_service()))
    with open(OUTPUT_FILE, "w", encoding="utf-8") as output:
        output.write(build_html(items))
    print(f"✅ {OUTPUT_FILE} gerado com {len(items)} produtos Virais Natal.")


if __name__ == "__main__":
    main()
