"""
generate.py — v3 (Brand ML)
"""

import json, os, re
from decimal import Decimal, InvalidOperation
from datetime import datetime, date, timezone, timedelta
from google.oauth2 import service_account
from googleapiclient.discovery import build

SPREADSHEET_ID = "1RM03Bn9rVpZ8KND_Y57YqK675z7peYnIekYvz2XnUMw"
DATA_START_ROW = 6
OUTPUT_FILE = "index.html"

MONTH_PT = ["","Janeiro","Fevereiro","Março","Abril","Maio","Junho",
            "Julho","Agosto","Setembro","Outubro","Novembro","Dezembro"]

def _norm(s):
    """Normaliza nome de aba: minúsculo, sem acento, sem espaços extras."""
    import unicodedata
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", "", s).lower()

def get_sheet_names(service):
    """Retorna as abas do mês atual e do mês anterior (cupons podem virar o mês)."""
    from datetime import timezone, timedelta
    now_brt = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-3)))

    def label(delta):
        m = now_brt.month + delta
        y = now_brt.year
        if m < 1: m, y = 12, y - 1
        if m > 12: m, y = 1, y + 1
        return f"{MONTH_PT[m]}/{str(y)[-2:]}"

    meta = service.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute()
    sheets = [s["properties"]["title"] for s in meta["sheets"]]
    by_norm = {_norm(t): t for t in sheets}
    print(f"   Abas encontradas: {sheets}")

    selected = []
    for delta, nome in [(0, "mês atual"), (-1, "mês anterior")]:
        wanted = label(delta)
        real = by_norm.get(_norm(wanted))
        if real:
            print(f"   Aba {nome}: '{real}' ✅")
            selected.append(real)
        else:
            print(f"   ⚠️ Aba {nome} '{wanted}' NÃO encontrada")

    if not selected:
        raise RuntimeError(f"Nenhuma aba encontrada. Abas disponíveis: {sheets}")
    return selected

COL = {
    "acao": 0, "hora_inicio": 1, "dia_inicio": 2, "dia_fim": 3,
    "valor_desconto": 4, "min_compra": 5, "desconto_max": 6,
    "status_cupom": 7, "nome_cupom": 8, "id_cupom": 9,
    "texto_legal": 10, "tipo_cupom": 11, "containers": 12,
    "status_budget": 18,  # Coluna S
}

def get_service():
    sa_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not sa_json:
        raise RuntimeError("Secret GOOGLE_SERVICE_ACCOUNT_JSON não encontrado.")
    info = json.loads(sa_json)
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    return build("sheets", "v4", credentials=creds)

def fetch_rows(service, sheet_name):
    range_name = f"'{sheet_name}'!A{DATA_START_ROW}:S5000"
    result = service.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=range_name).execute()
    return result.get("values", [])

def safe_get(row, idx, default=""):
    try:
        return row[idx].strip()
    except (IndexError, AttributeError):
        return default

def parse_date(s):
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except ValueError:
        return None

def days_left(s):
    d = parse_date(s)
    return (d - date.today()).days if d else 9999

def is_active(s):
    return days_left(s) >= 0

def is_started(dia_inicio, hora_inicio):
    """Retorna True se o cupom já iniciou (considera data + hora de Brasília)."""
    try:
        from datetime import timezone, timedelta
        now_brt = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-3)))
        # Tenta combinar data + hora
        hora_inicio = hora_inicio.strip() if hora_inicio else ""
        if hora_inicio:
            # Formatos possíveis: "09:00", "9:00", "09:00:00"
            hora_clean = hora_inicio[:5]  # pega HH:MM
            dt_inicio = datetime.strptime(f"{dia_inicio} {hora_clean}", "%d/%m/%Y %H:%M")
            dt_inicio = dt_inicio.replace(tzinfo=timezone(timedelta(hours=-3)))
            return now_brt >= dt_inicio
        else:
            # Sem hora definida, verifica só a data
            d = parse_date(dia_inicio)
            return d <= now_brt.date() if d else False
    except Exception:
        return True  # em caso de erro, exibe o cupom

def extract_container(url_raw):
    """Extrai container. Se for URL com padrão _Container_, extrai o nome.
    Se for texto simples (ex: nome de loja), usa como está."""
    raw = url_raw.strip().rstrip(".")
    if not raw:
        return "", ""
    m = re.search(r"_Container_([^\s/\\|]+)", raw)
    if m:
        return raw, m.group(1)
    # Texto simples (ex: "Magazine Luiza") — não é URL, mas é uma restrição válida
    if raw.startswith("http"):
        return raw, raw  # URL sem padrão _Container_, usa a própria URL como nome
    return "", raw  # Nome de loja sem URL — sem link, mas com nome para exibir

def normalize_discount_value(val):
    """Interpreta percentuais acima de 100% como valor absoluto em reais."""
    raw = str(val or "").strip()
    match = re.fullmatch(r"(?:R\$\s*)?([+-]?[\d.,]+)\s*%", raw, re.IGNORECASE)
    if not match:
        return raw

    number = match.group(1)
    if "," in number and "." in number:
        if number.rfind(",") > number.rfind("."):
            number = number.replace(".", "").replace(",", ".")
        else:
            number = number.replace(",", "")
    elif "," in number:
        number = number.replace(".", "").replace(",", ".")
    elif number.count(".") > 1:
        number = number.replace(".", "")
    elif "." in number and len(number.rsplit(".", 1)[1]) != 2:
        number = number.replace(".", "")

    try:
        percent = Decimal(number)
    except InvalidOperation:
        return raw
    if percent <= 100:
        return raw

    amount = percent / Decimal("100")
    formatted = format(amount, ",.2f").replace(",", "_").replace(".", ",").replace("_", ".")
    return f"R$ {formatted}"


def discount_num(val):
    """Extrai o número, preservando se é % ou R$."""
    try:
        return int(re.sub(r"[^\d]", "", val.split(",")[0]))
    except:
        return 0

def is_reais(val):
    """Retorna True se o valor do desconto está em reais (R$) em vez de percentual."""
    return "R$" in val or "r$" in val.lower()

CATEGORIAS_PT = [
    (r"mar\s*aberto",                  "Todo o site"),
    (r"seller",                         "Seleção Vendedores"),
    (r"toys|baby|babies|babys",         "Brinquedos e Bebês"),
    (r"tech|electronic",                "Tecnologia e Eletrodomésticos"),
    (r"furnishing|houseware|furniture", "Casa e Decoração"),
    (r"fashion",                        "Moda"),
    (r"construction|industry",          "Construção e Indústria"),
    (r"beauty",                         "Beleza"),
    (r"vehicle|automotive",             "Acessórios para Veículos"),
    (r"sport",                          "Esportes"),
    (r"health",                         "Saúde"),
    (r"^e!$|entertainment",             "Entretenimento"),
    (r"cpg|consumer",                   "Bens de Consumo"),
]

def categoria_pt(acao):
    """Traduz a categoria (coluna A). Se não reconhecer, mantém o texto original (ex: nome de loja)."""
    a = (acao or "").strip().lower()
    for pat, label in CATEGORIAS_PT:
        if re.search(pat, a):
            return label
    return (acao or "").strip()

def sort_key(c):
    """Prioridade: 1) Todo o site  2) demais categorias  3) Seleção Vendedores.
    Dentro de cada grupo: expira primeiro -> maior desconto (%)."""
    if c["is_mar_aberto"]:
        tier = 0
    elif c["categoria"] == "Seleção Vendedores":
        tier = 2
    else:
        tier = 1
    return (tier, c["days_left"], -c["discount_num"])

def parse_coupons(rows):
    coupons = []
    for row in rows:
        acao = safe_get(row, COL["acao"])
        dia_inicio = safe_get(row, COL["dia_inicio"])
        dia_fim = safe_get(row, COL["dia_fim"])
        status_budget = safe_get(row, COL["status_budget"])
        if not acao or not dia_inicio or not dia_fim: continue
        if status_budget != "Tem verba" and categoria_pt(acao) != "Seleção Vendedores": continue
        if not is_active(dia_fim): continue
        hora_inicio = safe_get(row, COL["hora_inicio"])
        if not is_started(dia_inicio, hora_inicio): continue
        container_url, container_name = extract_container(safe_get(row, COL["containers"]))
        dl = days_left(dia_fim)
        valor_desconto_raw = normalize_discount_value(safe_get(row, COL["valor_desconto"]))
        dn = discount_num(valor_desconto_raw)
        eh_reais = is_reais(valor_desconto_raw)
        coupons.append({
            "nome": safe_get(row, COL["nome_cupom"]),
            "acao": acao,
            "dia_inicio": dia_inicio,
            "dia_fim": dia_fim,
            "valor_desconto": valor_desconto_raw,
            "min_compra": safe_get(row, COL["min_compra"]),
            "desconto_max": safe_get(row, COL["desconto_max"]),
            "container_url": container_url,
            "container_name": container_name,
            "is_mar_aberto": "mar aberto" in acao.lower(),
            "days_left": dl,
            "discount_num": dn,
            "is_reais": eh_reais,
            "categoria": categoria_pt(acao),
        })
    coupons.sort(key=sort_key)
    return coupons

def to_js_array(coupons):
    return json.dumps(coupons, ensure_ascii=False, indent=2)

HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>Cupons Afiliados — Mercado Livre</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Montserrat:wght@400;600;700;800;900&display=swap" rel="stylesheet">
  <style>
    :root {{
      --yellow: #FFE600;
      --yellow-dark: #E6CF00;
      --blue: #0A0080;
      --blue-mid: #1A0099;
      --white: #FFFFFF;
      --bg: #F7F7F7;
      --text: #1A1A1A;
      --muted: #666;
      --border: #E8E8E8;
      --green: #00A650;
      --red: #E8003C;
      --orange: #FF6000;
      --radius-pill: 50px;
      --radius-card: 12px;
    }}
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: 'Montserrat', Arial, sans-serif; background: var(--bg); color: var(--text); }}

    /* ── HEADER ── */
    .hdr {{ background: var(--yellow); padding: 0 24px; height: 64px; display: flex; align-items: center; justify-content: space-between; position: sticky; top: 0; z-index: 100; box-shadow: 0 2px 8px rgba(0,0,0,.12); }}
    .hdr-logo {{ display: flex; align-items: center; gap: 12px; text-decoration: none; }}
    .hdr-pill {{ background: var(--blue); color: var(--yellow); font-size: 13px; font-weight: 900; padding: 6px 18px; border-radius: var(--radius-pill); letter-spacing: -.01em; white-space: nowrap; }}
    .hdr-sub {{ font-size: 12px; font-weight: 700; color: var(--blue); opacity: .65; text-transform: uppercase; letter-spacing: .06em; }}
    .hdr-ts {{ font-size: 12px; font-weight: 600; color: var(--blue); opacity: .6; }}
    .hdr-nav {{ display: flex; gap: 8px; align-items: center; }}
    .hdr-link {{ font-size: 12px; font-weight: 700; color: var(--blue); text-decoration: none; padding: 6px 14px; border-radius: 50px; border: 2px solid var(--blue); opacity: .6; transition: opacity .15s; }}
    .hdr-link:hover {{ opacity: 1; }}
    .hdr-link.active {{ background: var(--blue); color: var(--yellow); opacity: 1; }}

    /* ── HERO ── */
    .hero {{ background: var(--blue); padding: 36px 24px 32px; }}
    .hero-inner {{ max-width: 1100px; margin: 0 auto; display: flex; align-items: center; justify-content: space-between; gap: 24px; flex-wrap: wrap; }}
    .hero-left h1 {{ font-size: clamp(24px,3.5vw,40px); font-weight: 900; color: var(--white); line-height: 1.1; letter-spacing: -.02em; }}
    .hero-left h1 span {{ color: var(--yellow); }}
    .hero-left p {{ font-size: 14px; color: rgba(255,255,255,.6); margin-top: 8px; font-weight: 600; }}
    .hero-pills {{ display: flex; gap: 10px; flex-wrap: wrap; }}
    .hero-stat {{ background: rgba(255,255,255,.08); border: 1.5px solid rgba(255,230,0,.25); border-radius: var(--radius-pill); padding: 10px 20px; display: flex; flex-direction: column; align-items: center; gap: 2px; }}
    .hero-stat-n {{ font-size: 26px; font-weight: 900; color: var(--yellow); line-height: 1; }}
    .hero-stat-l {{ font-size: 10px; font-weight: 700; color: rgba(255,255,255,.5); text-transform: uppercase; letter-spacing: .08em; }}

    /* ── TOOLBAR ── */
    .toolbar {{ background: var(--white); border-bottom: 1px solid var(--border); padding: 12px 24px; position: sticky; top: 64px; z-index: 90; }}
    .toolbar-inner {{ max-width: 1100px; margin: 0 auto; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .filter-btn {{ background: var(--white); border: 2px solid var(--border); color: var(--muted); font-family: 'Montserrat', sans-serif; font-size: 13px; font-weight: 700; padding: 6px 16px; border-radius: var(--radius-pill); cursor: pointer; transition: all .15s; white-space: nowrap; }}
    .filter-btn:hover {{ border-color: var(--blue); color: var(--blue); }}
    .filter-btn.active {{ background: var(--blue); border-color: var(--blue); color: var(--yellow); }}
    .filter-btn .cnt {{ font-size: 11px; opacity: .75; margin-left: 4px; }}
    .search {{ margin-left: auto; padding: 8px 16px; border: 2px solid var(--border); border-radius: var(--radius-pill); font-family: 'Montserrat', sans-serif; font-size: 13px; font-weight: 600; outline: none; width: 220px; transition: border-color .15s; }}
    .search:focus {{ border-color: var(--blue); }}

    /* ── LIST ── */
    .list-wrap {{ max-width: 1100px; margin: 24px auto; padding: 0 24px; display: flex; flex-direction: column; gap: 10px; }}

    /* ── CARD ── */
    .card {{ background: var(--white); border-radius: var(--radius-card); border: 1.5px solid var(--border); display: grid; grid-template-columns: 110px 1fr auto; overflow: hidden; transition: box-shadow .18s, transform .18s; }}
    .card:hover {{ box-shadow: 0 6px 24px rgba(0,0,0,.1); transform: translateY(-1px); }}

    /* accent stripe via left border */
    .card.site {{ border-left: 5px solid var(--green); }}
    .card.hoje {{ border-left: 5px solid var(--red); }}
    .card.breve {{ border-left: 5px solid var(--orange); }}

    /* badge */
    .card-badge {{ background: var(--blue); display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 0; padding: 0; }}
    .card.hoje .card-badge {{ background: var(--red); }}
    .card.site .card-badge {{ background: var(--green); }}
    .badge-n {{ font-size: 36px; font-weight: 900; color: #FFFFFF !important; line-height: 1; font-family: 'Montserrat', sans-serif; }}
    .card.hoje .badge-n, .card.site .badge-n {{ color: #FFFFFF !important; }}
    .badge-unit {{ font-size: 13px; font-weight: 800; color: rgba(255,255,255,.8); margin-top: -2px; }}
    .card.hoje .badge-unit, .card.site .badge-unit {{ color: rgba(255,255,255,.7); }}

    /* body */
    .card-body {{ padding: 16px 20px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }}
    .card-top {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .coupon-name {{ font-size: 20px; font-weight: 900; color: var(--text); letter-spacing: .01em; }}
    .pill-tag {{ font-size: 10px; font-weight: 800; padding: 3px 10px; border-radius: var(--radius-pill); text-transform: uppercase; letter-spacing: .06em; }}
    .pill-site {{ background: #E6F9EE; color: var(--green); }}
    .pill-cat {{ background: #EFEFFF; color: var(--blue); }}
    .pill-hot {{ background: #FFF0E6; color: var(--orange); }}
    .pill-expira {{ background: #FFE6EC; color: var(--red); }}

    .card-nums {{ display: flex; gap: 24px; flex-wrap: wrap; }}
    .num-item {{ display: flex; flex-direction: column; gap: 1px; }}
    .num-label {{ font-size: 9px; font-weight: 800; text-transform: uppercase; letter-spacing: .1em; color: var(--muted); }}
    .num-val {{ font-size: 15px; font-weight: 800; color: var(--text); }}
    .num-val.green {{ color: var(--green); }}

    .card-footer {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
    .date-txt {{ font-size: 12px; font-weight: 600; color: var(--muted); }}
    .expiry-pill {{ font-size: 11px; font-weight: 800; padding: 3px 10px; border-radius: var(--radius-pill); }}
    .expiry-pill.ok {{ background: #E6F9EE; color: var(--green); }}
    .expiry-pill.hoje {{ background: #FFE6EC; color: var(--red); }}
    .expiry-pill.breve {{ background: #FFF0E6; color: var(--orange); }}

    .container-row {{ display: flex; align-items: center; gap: 6px; }}
    .container-icon {{ font-size: 12px; }}
    .container-lbl {{ font-size: 11px; font-weight: 700; color: var(--muted); flex-shrink: 0; }}
    .container-link {{ font-size: 11px; font-weight: 800; color: var(--blue); background: #EFEFFF; border: 1.5px solid #C8C8FF; text-decoration: none; padding: 3px 12px; border-radius: 50px; white-space: nowrap; transition: background .15s; }}
    .container-link:hover {{ background: #DDDEFF; text-decoration: none; }}
    .container-link:hover {{ text-decoration: underline; }}
    .site-pill {{ font-size: 11px; font-weight: 800; background: #E6F9EE; color: var(--green); padding: 3px 10px; border-radius: var(--radius-pill); }}

    /* action */
    .card-action {{ padding: 20px 16px; display: flex; align-items: center; justify-content: center; border-left: 1px solid var(--border); min-width: 120px; }}
    .copy-btn {{ background: var(--yellow); border: none; border-radius: var(--radius-pill); padding: 11px 20px; font-family: 'Montserrat', sans-serif; font-size: 13px; font-weight: 900; color: var(--blue); cursor: pointer; transition: background .12s, transform .1s; width: 100%; white-space: nowrap; }}
    .copy-btn:hover {{ background: var(--yellow-dark); transform: scale(1.03); }}
    .copy-btn.copied {{ background: var(--green); color: white; }}

    /* empty */
    .empty {{ text-align: center; padding: 64px 24px; color: var(--muted); font-size: 15px; font-weight: 700; background: var(--white); border-radius: var(--radius-card); border: 1.5px solid var(--border); display: none; }}
    .empty.show {{ display: block; }}

    /* footer */
    .footer {{ text-align: center; padding: 32px 24px; font-size: 12px; font-weight: 600; color: var(--muted); border-top: 1px solid var(--border); margin-top: 16px; }}

    @media (max-width: 640px) {{
      .card {{ grid-template-columns: 80px 1fr; }}
      .card-action {{ display: none; }}
      .search {{ width: 130px; }}
      .badge-n {{ font-size: 26px; }}
    }}
  

    @media(max-width:640px){{
      .hdr{{height:auto;min-height:64px;padding:10px 16px;flex-wrap:wrap}}
      .hdr-nav{{display:flex;order:3;width:100%;overflow-x:auto;flex-wrap:nowrap;padding-bottom:4px}}
      .hdr-link{{white-space:nowrap}}
      .hdr-ts{{margin-left:auto}}
    }}
    /* Tema natalino */
    :root {{
      --yellow:#E3B341;--yellow-dark:#C7932E;--blue:#174734;--blue-mid:#245C43;
      --white:#FFFEF9;--bg:#F6F2E8;--text:#23352B;--muted:#66736B;--border:#DED9CD;
      --green:#2E7046;--red:#B53643;--orange:#B86D2E;
    }}
    .hero-left h1{{color:#FFFEF9}}
    .hero-left h1 span{{color:#F2C75C}}
    .hdr{{background:#174734;border-bottom:1px solid #2C6549}}
    .hdr-pill{{background:#E3B341;color:#174734}}
    .hdr-sub,.hdr-ts{{color:#EAF2EC;opacity:1}}
    .hdr-link{{color:#F2F6F2;border-color:rgba(255,255,255,.35);opacity:.9}}
    .hdr-link.active{{background:#E3B341;border-color:#E3B341;color:#174734}}
    .hdr-link.natal-link{{background:#B53643;border-color:#B53643;color:#fff;opacity:1}}
    .hero{{background:linear-gradient(135deg,#174734 0%,#245C43 100%)}}
    .hero-left p{{color:rgba(255,255,255,.78)}}
    .hero-stat{{background:rgba(255,255,255,.09);border-color:rgba(227,179,65,.4)}}
    .hero-stat-n{{color:#F2C75C}}
    .hero-stat-l{{color:rgba(255,255,255,.72)}}
    .toolbar{{background:#FBF9F2;border-color:#DED9CD}}
    .search{{background:#FFFEF9;color:#23352B}}
    .search::placeholder{{color:#7C877F}}
    .card{{background:#FFFEF9}}
    .card-action{{border-color:#DED9CD}}
    .empty{{background:#FFFEF9}}
    .disclaimer p{{background:#FFFEF9;color:#5F6C63}}
    .footer{{border-color:#DED9CD}}
    .pill-site,.site-pill,.expiry-pill.ok{{background:#E6F1E6;color:#28623D}}
    .pill-cat{{background:#EAF0E8;color:#174734}}
    .pill-hot,.expiry-pill.breve{{background:#FBF0DA;color:#935A18}}
    .pill-expira,.expiry-pill.hoje{{background:#F8E7E8;color:#A22E3C}}
    .container-link{{background:#F5EDD7;border-color:#E6D29B;color:#725414}}
    .container-link:hover{{background:#EFE1B9}}
    .card-badge{{background:#174734}}
    .card.hoje .card-badge{{background:#B53643}}
    .card.site .card-badge{{background:#2E7046}}
    .copy-btn{{background:#E3B341;color:#174734}}
    .copy-btn:hover{{background:#C7932E}}
  </style>
</head>
<body>

<header class="hdr">
  <a class="hdr-logo" href="#">
    <div class="hdr-pill">Cupons Afiliados</div>
    <span class="hdr-sub">Mercado Livre</span>
  </a>
  <nav class="hdr-nav">
    <a class="hdr-link active" href="index.html">Cupons</a>
    <a class="hdr-link" href="ganhos-extras.html">Ganhos Extras</a>
    <a class="hdr-link" href="cupons-extras.html">Cupons Extras</a>
    <a class="hdr-link" href="ofertas-diarias.html">Ofertas de hoje</a>
    <a class="hdr-link natal-link" href="virais-natal.html">🎄 Virais para Natal</a>
  </nav>
  <span class="hdr-ts">Atualizado em {generated_at}</span>
</header>

<div class="hero">
  <div class="hero-inner">
    <div class="hero-left">
      <h1>Cupons disponíveis<br>— {month_label}</h1>
      <p>Atualização automática</p>
    </div>
    <div class="hero-pills" id="hero-stats"></div>
  </div>
</div>

<div class="toolbar">
  <div class="toolbar-inner">
    <div id="filters" style="display:contents"></div>
    <input class="search" id="search" type="search" placeholder="🔍  Buscar cupom…"/>
  </div>
</div>

<div class="list-wrap">
  <div id="list"></div>
  <div class="empty" id="empty">Nenhum cupom encontrado para esse filtro.</div>
</div>

<div class="disclaimer" style="max-width:1100px;margin:0 auto 0;padding:0 24px 16px;"><p style="font-size:12px;font-weight:600;color:#888;background:#fff;border:1.5px solid #E8E8E8;border-radius:8px;padding:12px 16px;line-height:1.6;">⚠️ <strong>Atenção:</strong> Os cupons listados têm verba confirmada no momento da última atualização, mas podem ser encerrados antecipadamente sem aviso prévio. Sempre verifique a validade antes de divulgar.</p></div>
  <div class="footer">
  Fonte: Controle Cupons {month_label} · Afiliados Mercado Livre
</div>

<script>
const COUPONS = {coupons_json};

function dl(s){{
  const[d,m,y]=s.split('/').map(Number);
  return Math.round((new Date(y,m-1,d)-new Date(new Date().toDateString()))/86400000);
}}
function expInfo(c){{
  const d=dl(c.dia_fim);
  if(d<0)return{{l:'Expirado',cls:''}};
  if(d===0)return{{l:'Expira hoje',cls:'hoje'}};
  if(d<=3)return{{l:d+'d restantes',cls:'breve'}};
  return{{l:'Válido até '+c.dia_fim,cls:'ok'}};
}}
function cardCls(c){{
  if(c.is_mar_aberto)return'site';
  const d=dl(c.dia_fim);
  if(d===0)return'hoje';
  if(d<=3)return'breve';
  return'';
}}
let af='all', sq='';
function matches(c){{
  if(af==='mar'&&!c.is_mar_aberto)return false;
  if(af!=='all'&&af!=='mar'&&c.categoria!==af)return false;
  if(sq){{
    const q=sq.toLowerCase();
    return c.nome.toLowerCase().includes(q)||(c.container_name||'').toLowerCase().includes(q)||(c.categoria||'').toLowerCase().includes(q);
  }}
  return true;
}}
function buildFilters(){{
  const cats={{}};
  COUPONS.forEach(c=>{{if(!c.is_mar_aberto)cats[c.categoria]=(cats[c.categoria]||0)+1;}});
  const mar=COUPONS.filter(c=>c.is_mar_aberto).length;
  const keys=Object.keys(cats).sort((a,b)=>{{
    const la=a==='Seleção Vendedores'?1:0, lb=b==='Seleção Vendedores'?1:0;
    return la-lb||cats[b]-cats[a]||a.localeCompare(b,'pt');
  }});
  const esc=s=>s.replace(/&/g,'&amp;').replace(/"/g,'&quot;');
  let html='<button class="filter-btn active" data-f="all">Todos <span class="cnt">'+COUPONS.length+'</span></button>';
  if(mar)html+='<button class="filter-btn" data-f="mar">🌐 Todo o site <span class="cnt">'+mar+'</span></button>';
  keys.forEach(k=>{{html+='<button class="filter-btn" data-f="'+esc(k)+'">'+esc(k)+' <span class="cnt">'+cats[k]+'</span></button>';}});
  const box=document.getElementById('filters');
  box.innerHTML=html;
  box.querySelectorAll('.filter-btn').forEach(b=>{{
    b.addEventListener('click',()=>{{
      box.querySelectorAll('.filter-btn').forEach(x=>x.classList.remove('active'));
      b.classList.add('active');af=b.dataset.f;render();
    }});
  }});
}}
function renderCard(c){{
  const exp=expInfo(c),cls=cardCls(c);
  const catLabel=c.categoria;
  const catCls=c.is_mar_aberto?'pill-site':'pill-cat';
  const container=c.container_url
    ?`<a class="container-link" href="${{c.container_url}}" target="_blank" rel="noopener">Ver lista</a>`
    :c.container_name
      ?`<span class="container-link" style="cursor:default">${{c.container_name}}</span>`
      :`<a class="container-link" href="https://www.mercadolivre.com.br/" target="_blank" rel="noopener">Ver site completo</a>`;
  const hotTag=(!c.is_reais && c.discount_num>=20)?'<span class="pill-tag pill-hot">🔥 Destaque</span>':'';
  const expTag=cls==='hoje'||cls==='breve'?`<span class="pill-tag pill-expira">${{exp.l}}</span>`:'';
  const badgeUnit=c.is_reais?'R$ OFF':'% OFF';
  return`<div class="card ${{cls}}">
  <div class="card-badge">
    <div class="badge-n" style="color:#FFFFFF !important">${{c.discount_num}}</div>
    <div class="badge-unit">${{badgeUnit}}</div>
  </div>
  <div class="card-body">
    <div class="card-top">
      <span class="coupon-name">${{c.nome}}</span>
      <span class="pill-tag ${{catCls}}">${{catLabel}}</span>
      ${{hotTag}}${{expTag}}
    </div>
    <div class="card-nums">
      <div class="num-item"><span class="num-label">Desconto</span><span class="num-val green">${{c.valor_desconto}}</span></div>
      <div class="num-item"><span class="num-label">Compra mínima</span><span class="num-val">R$${{c.min_compra}}</span></div>
      <div class="num-item"><span class="num-label">Desconto máx.</span><span class="num-val">R$${{c.desconto_max}}</span></div>
      <div class="num-item"><span class="num-label">Período</span><span class="num-val">${{c.dia_inicio}} → ${{c.dia_fim}}</span></div>
    </div>
    <div class="container-row">
      <span class="container-icon">📦</span>
      <span class="container-lbl">Lista:</span>
      ${{container}}
    </div>
  </div>
  <div class="card-action">
    <button class="copy-btn" onclick="copy(this,'${{c.nome}}')">Copiar código</button>
  </div>
</div>`;
}}
function counts(){{
  const n=COUPONS;
  const pct=n.filter(c=>!c.is_reais);
  const maxD=pct.length?Math.max(...pct.map(c=>c.discount_num)):0;
  const hoje=n.filter(c=>dl(c.dia_fim)===0).length;
  document.getElementById('hero-stats').innerHTML=`
    <div class="hero-stat"><div class="hero-stat-n">${{n.length}}</div><div class="hero-stat-l">Cupons ativos</div></div>
    <div class="hero-stat"><div class="hero-stat-n">${{n.filter(c=>c.is_mar_aberto).length}}</div><div class="hero-stat-l">Todo o site</div></div>
    <div class="hero-stat"><div class="hero-stat-n">${{maxD}}%</div><div class="hero-stat-l">Maior desconto</div></div>
    ${{hoje?`<div class="hero-stat"><div class="hero-stat-n" style="color:var(--red)">${{hoje}}</div><div class="hero-stat-l">Expiram hoje</div></div>`:''}}
  `;
}}
function render(){{
  const v=COUPONS.filter(matches);
  document.getElementById('list').innerHTML=v.map(renderCard).join('');
  document.getElementById('empty').classList.toggle('show',v.length===0);
}}
function copy(btn,code){{
  navigator.clipboard.writeText(code).catch(()=>{{
    const e=document.createElement('textarea');e.value=code;
    document.body.appendChild(e);e.select();document.execCommand('copy');e.remove();
  }});
  btn.textContent='✓ Copiado!';btn.classList.add('copied');
  setTimeout(()=>{{btn.textContent='Copiar código';btn.classList.remove('copied')}},2000);
}}
document.getElementById('search').addEventListener('input',e=>{{sq=e.target.value.trim();render()}});
counts();buildFilters();render();
</script>
</body>
</html>
"""

def generate_html(coupons):
    now = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-3)))
    months = ["","Janeiro","Fevereiro","Março","Abril","Maio","Junho",
              "Julho","Agosto","Setembro","Outubro","Novembro","Dezembro"]
    html = HTML_TEMPLATE.format(
        generated_at=datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M"),
        month_label=f"{months[now.month]} {now.year}",
        coupons_json=to_js_array(coupons),
    )
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ {OUTPUT_FILE} gerado com {len(coupons)} cupons")

if __name__ == "__main__":
    print("🔐 Autenticando na Google Sheets API…")
    service = get_service()
    print("📊 Detectando abas (mês atual + anterior)…")
    sheet_names = get_sheet_names(service)

    all_coupons, seen = [], set()
    for sheet_name in sheet_names:
        rows = fetch_rows(service, sheet_name)
        found = parse_coupons(rows)
        print(f"   [{sheet_name}] {len(rows)} linhas lidas → {len(found)} cupons com 'Tem verba'")
        for c in found:
            key = (c["nome"], c["acao"], c["dia_inicio"], c["dia_fim"], c["container_url"], c["container_name"])
            if key in seen:
                continue
            seen.add(key)
            all_coupons.append(c)

    all_coupons.sort(key=sort_key)
    print(f"   Total: {len(all_coupons)} cupons únicos")
    generate_html(all_coupons)
