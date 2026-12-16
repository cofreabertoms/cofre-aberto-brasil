#!/usr/bin/env python3
"""Gera capa, painéis por UF, busca, ranking e sitemap em site/.

Bloco 3 da V1. Lê só o que já foi coletado (dados/deputados.json,
dados/ceap/2026/<UF>.json, dados/senado/). Número que a base não tem entra
como "não verificado" com motivo — nunca zero, nunca estimativa disfarçada.
Busca: índice JSON próprio embutido em site/busca-indice.js (sem servidor);
a troca por Pagefind fica para o workflow de publicação, conforme o plano.
Layout do Cofre Aberto MS, via scripts/layout.py (CSS/menu/pagina únicos).
"""
import glob
import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerar_fichas import AGORA, CSS, DADOS, SITE, brl, data_br, esc, pagina, slug
from layout import contador

BASE_URL = "https://cofreabertobrasil.com.br/"  # domínio do plano; ainda não registrado/publicado

UFS = {
    "AC": "Acre", "AL": "Alagoas", "AM": "Amazonas", "AP": "Amapá", "BA": "Bahia",
    "CE": "Ceará", "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás",
    "MA": "Maranhão", "MG": "Minas Gerais", "MS": "Mato Grosso do Sul", "MT": "Mato Grosso",
    "PA": "Pará", "PB": "Paraíba", "PE": "Pernambuco", "PI": "Piauí", "PR": "Paraná",
    "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte", "RO": "Rondônia", "RR": "Roraima",
    "RS": "Rio Grande do Sul", "SC": "Santa Catarina", "SE": "Sergipe", "SP": "São Paulo",
    "TO": "Tocantins",
}
# Mapa em blocos: (coluna, linha) de cada UF, como no protótipo aprovado.
BLOCOS = {
    "RR": (2, 0), "AP": (6, 0),
    "AM": (1, 1), "PA": (4, 1), "MA": (6, 1), "CE": (7, 1), "RN": (8, 1),
    "AC": (0, 2), "RO": (1, 2), "MT": (2, 2), "TO": (4, 2), "PI": (6, 2), "PE": (7, 2), "PB": (8, 2),
    "GO": (3, 3), "DF": (4, 3), "BA": (5, 3), "SE": (7, 3), "AL": (8, 3),
    "MS": (2, 4), "MG": (4, 4), "ES": (6, 4),
    "PR": (3, 5), "SP": (4, 5), "RJ": (5, 5),
    "SC": (3, 6), "RS": (3, 7),
}

CSS_EXTRA = """
.grade{grid-template-columns:repeat(auto-fill,minmax(170px,1fr))}
.mapa{display:grid;grid-template-columns:repeat(9,1fr);gap:6px;max-width:640px;margin:18px 0}
.bloco{aspect-ratio:1;border-radius:var(--raio-2);display:flex;flex-direction:column;align-items:center;justify-content:center;
 text-decoration:none;font-family:Sora,Inter,sans-serif;font-weight:800;border:1px solid var(--border);min-height:44px}
.bloco small{font-family:"JetBrains Mono",ui-monospace,monospace;font-weight:600;font-size:11px;opacity:.85}
.busca{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}
.busca input,.busca select{padding:12px 14px;border-radius:var(--raio-1);border:1px solid var(--border);
 background:var(--surface-2);color:var(--ink);font:inherit;font-size:16px}
.busca input:focus,.busca select:focus{outline:2px solid var(--accent);outline-offset:1px}
.busca input{flex:1;min-width:220px}
@media (max-width:640px){.mapa{gap:4px}.bloco{font-size:.72rem}.bloco small{font-size:9px}}
.hero-numero{font-family:Sora,Inter,sans-serif;font-weight:800;letter-spacing:-.02em;
font-size:clamp(2rem,5.4vw,3.6rem);line-height:1.05;color:var(--accent);
text-shadow:0 2px 26px rgba(0,0,0,.55);margin:0}
.hero-numero-rot{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:.76rem;
letter-spacing:.12em;text-transform:uppercase;color:#c3c8d2;margin:0}
.grafico-meses{display:grid;grid-template-columns:repeat(12,1fr);gap:8px;align-items:end;
height:190px;margin:18px 0 6px;padding:18px 18px 10px;background:var(--surface);
border:1px solid var(--border-soft);border-radius:var(--raio-3)}
.grafico-meses .mes{display:flex;flex-direction:column;justify-content:flex-end;height:100%;text-align:center}
.grafico-meses .col{background:linear-gradient(180deg,#f5c842,#c98500);border-radius:6px 6px 0 0;min-height:2px}
.grafico-meses .val{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:.64rem;color:var(--ink-soft);margin-bottom:5px}
.grafico-meses .rot{font-size:.68rem;color:var(--ink-caption);margin-top:6px;text-transform:uppercase}
.bloco{cursor:pointer}
.bloco.selecionado{outline:3px solid var(--accent);outline-offset:2px}
@media(max-width:700px){.grafico-meses{gap:4px;padding:12px 8px 8px;height:150px}
.grafico-meses .val{display:none}}
/* capa de abertura — mesma composição da Home do Cofre Aberto MS:
   foto do cofre em tela cheia, texto à direita sobre véu escuro */
.hero{position:relative;margin:-30px calc(50% - 50vw) 10px;min-height:min(82vh,780px);
display:flex;align-items:center;overflow:hidden;isolation:isolate;background:#1d1e21}
.hero-foto{position:absolute;inset:0;z-index:-2;display:block}
.hero-foto img{width:100%;height:100%;object-fit:cover;object-position:left center;display:block}
.hero::after{content:"";position:absolute;inset:0;z-index:-1;pointer-events:none;
background:linear-gradient(90deg,rgba(7,9,16,0) 38%,rgba(7,9,16,.42) 56%,rgba(7,9,16,.76) 78%,rgba(7,9,16,.86) 100%),
linear-gradient(180deg,rgba(7,9,16,.3) 0,rgba(7,9,16,0) 18%,rgba(7,9,16,0) 74%,var(--bg) 100%)}
.hero-conteudo{width:100%;padding:56px 40px;display:flex;justify-content:flex-end}
.hero-texto{display:grid;gap:20px;width:min(460px,42%)}
.hero-eyebrow{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:.74rem;
letter-spacing:.14em;text-transform:uppercase;color:#c3c8d2;margin:0}
.hero h1{font-family:Sora,Inter,sans-serif;font-weight:800;
font-size:clamp(2.2rem,3.6vw,3.6rem);line-height:.98;text-transform:uppercase;
margin:0;text-shadow:0 2px 30px rgba(0,0,0,.6)}
.hero h1 em{display:block;font-style:normal;color:#f5c842;
text-shadow:0 2px 24px rgba(0,0,0,.45)}
.hero-lead{font-size:1rem;color:#c3c8d2;margin:0;line-height:1.65;
text-shadow:0 1px 12px rgba(0,0,0,.6)}
.hero-btns{display:flex;gap:12px;flex-wrap:wrap}
.btn-primary{background:linear-gradient(135deg,#f5c842,#e8a020);color:#0f1117;
border-radius:10px;padding:13px 22px;font-weight:700;text-decoration:none}
.btn-primary:hover{background:linear-gradient(135deg,#ffd75e,#f0ad2c)}
.btn-secondary{background:rgba(7,9,16,.55);backdrop-filter:blur(8px);color:var(--ink);
border:1px solid var(--border);border-radius:10px;padding:13px 22px;
font-weight:600;text-decoration:none}
.btn-secondary:hover{border-color:#f5c842;color:#f5c842}
.hero-badge{display:inline-flex;align-items:center;gap:6px;width:fit-content;
background:rgba(15,17,23,.7);backdrop-filter:blur(8px);border:1px solid var(--border);
border-radius:20px;padding:5px 14px;font-size:.78rem;color:var(--ink-soft)}
.hero-badge .ponto{color:var(--positive)}
@media(max-width:900px){.hero{margin:-22px calc(50% - 50vw) 8px}}
@media(max-width:860px){
.hero{display:block;min-height:0;padding:0 0 40px}
.hero-foto{position:relative;z-index:0}
.hero-foto img{height:auto;aspect-ratio:4/3}
.hero::after{background:linear-gradient(180deg,rgba(7,9,16,0) 28%,var(--bg) 56%);z-index:0}
.hero-conteudo{position:relative;z-index:1;margin-top:-12vw;padding:0 20px}
.hero-texto{width:100%}}
"""

MOTIVO_CEAP = ("a coleta nacional da CEAP da Câmara ainda não rodou nesta base. "
               "Entra completa, com as notas uma a uma, assim que a coleta "
               "nacional rodar.")
MOTIVO_CEAP_NACIONAL = ("nenhuma nota consta no arquivo anual oficial da CEAP na "
                        "coleta mais recente; a fonte não informa se é cota não "
                        "usada, posse recente ou defasagem de apresentação.")


def carregar():
    dep_base = json.load(open(DADOS / "deputados.json", encoding="utf-8"))
    sen_base = json.load(open(DADOS / "senado/senadores.json", encoding="utf-8"))
    ceap, ceap_ufs, coleta_ceap = {}, set(), None
    for f in sorted(glob.glob(str(DADOS / "ceap/2026/??.json"))):
        d = json.load(open(f, encoding="utf-8"))
        coleta_ceap = d.get("ultimaAtualizacao") or coleta_ceap
        ceap_ufs.add(d["uf"])
        for pid, dep in d["deputados"].items():
            ceap[str(pid)] = dep
    notas_senado = 0
    for f in glob.glob(str(DADOS / "senado/notas/??.json")):
        notas_senado += json.load(open(f, encoding="utf-8"))["totalNotas"]
    # Slugs na mesma ordem de gerar_fichas.py, para os links baterem com as fichas.
    usados, slug_dep = set(), {}
    for d in dep_base["deputados"]:
        slug_dep[d["id"]] = slug(d["nome"], d["uf"], usados, d["id"])
    usados, slug_sen = set(), {}
    for s in sen_base["senadores"]:
        slug_sen[s["id"]] = slug(s["nome"], s["uf"], usados, s["id"])
    return dep_base, sen_base, ceap, ceap_ufs, coleta_ceap, notas_senado, slug_dep, slug_sen


def rodape(coleta_senado, coleta_ceap):
    return (f'Fontes oficiais: Senado Federal (coleta de {data_br(coleta_senado)}) e '
            f'Câmara dos Deputados (CEAP nacional coletada de {data_br(coleta_ceap)}). '
            f'Página gerada em {AGORA.strftime("%d/%m/%Y")} (America/Campo_Grande). '
            f'Metodologia: conferência na fonte oficial, divergência visível sem tolerância, '
            f'ausência de dado é "não verificado" com motivo, nunca zero. '
            f'Gasto alto é sinal de atenção, não irregularidade.')


def cor_bloco(media, minimo, maximo):
    """Dourado mais forte = cota média maior. Texto escuro nos blocos claros."""
    t = 0.15 + 0.85 * (media - minimo) / (maximo - minimo) if maximo > minimo else 0.5
    r = int(22 + (245 - 22) * t); g = int(26 + (200 - 26) * t); b = int(35 + (66 - 35) * t)
    texto = "#070910" if t > 0.45 else "#f0f3fa"
    return f"background:rgb({r},{g},{b});color:{texto}"


BUSCA_HTML = """
<div class="busca">
<input id="q" type="search" placeholder="Buscar parlamentar ou município" aria-label="Buscar parlamentar ou município">
<select id="casa" aria-label="Casa"><option value="">Câmara e Senado</option>
<option value="Deputado federal">Câmara</option><option value="Senador">Senado</option>
<option value="Município">Municípios</option></select>
<select id="uf" aria-label="Estado"><option value="">Todos os estados</option>{opcoes_uf}</select>
</div><ul class="lista" id="resultados"></ul>
<script src="{prefixo}busca-indice.js"></script>
<script>
const norm=s=>(s||"").normalize("NFD").replace(/[\\u0300-\\u036f]/g,"").toLowerCase();
const q=document.getElementById("q"),casa=document.getElementById("casa"),
uf=document.getElementById("uf"),res=document.getElementById("resultados");
function buscar(){{
 const termo=norm(q.value.trim());
 const achados=INDICE_BUSCA.filter(p=>
  (!casa.value||p.casa===casa.value)&&(!uf.value||p.uf===uf.value)&&
  (!termo||norm(p.nome+" "+p.partido+" "+p.uf+" "+p.estado).includes(termo)));
 res.innerHTML=achados.slice(0,60).map(p=>
  `<li><a href="{prefixo}${{p.url}}">${{p.nome}}</a> <span class="meta">${{p.casa}} · ${{p.uf}}`+
  (p.partido?` · ${{p.partido}}`:"")+` · ${{p.detalhe||("cota 2026: "+p.cota)}}</span></li>`).join("")+
  (achados.length>60?`<li class="meta">Mostrando 60 de ${{achados.length}}. Refine a busca.</li>`:"")+
  (achados.length===0?`<li class="meta">Nada encontrado com esse termo.</li>`:"");
}}
[q,casa,uf].forEach(el=>el.addEventListener("input",buscar));buscar();
</script>
"""


def busca_html(prefixo):
    opcoes = "".join(f'<option value="{uf}">{uf} — {UFS[uf]}</option>' for uf in sorted(UFS))
    return BUSCA_HTML.format(opcoes_uf=opcoes, prefixo=prefixo)


def gerar():
    dep_base, sen_base, ceap, ceap_ufs, coleta_ceap, notas_senado, slug_dep, slug_sen = carregar()
    deputados, senadores = dep_base["deputados"], sen_base["senadores"]
    sen_com = [s for s in senadores if s.get("cotaGastaAno") is not None]
    sen_sem = [s for s in senadores if s.get("cotaGastaAno") is None]
    total_sen = round(sum(s["cotaGastaAno"] for s in sen_com), 2)
    media_sen = round(total_sen / len(sen_com), 2)
    dep_com = [d for d in deputados if str(d["id"]) in ceap]
    total_ceap = round(sum(ceap[str(d["id"])]["total"] for d in dep_com), 2)
    notas_ceap = sum(ceap[str(d["id"])]["totalNotas"] for d in dep_com)
    ceap_nacional = len(dep_com) >= 400 and len(ceap_ufs) >= 20

    por_uf_dep, por_uf_sen = defaultdict(list), defaultdict(list)
    for d in deputados:
        por_uf_dep[d["uf"]].append(d)
    for s in senadores:
        por_uf_sen[s["uf"]].append(s)
    media_uf = {}
    for uf, ss in por_uf_sen.items():
        xs = [s["cotaGastaAno"] for s in ss if s.get("cotaGastaAno") is not None]
        media_uf[uf] = round(sum(xs) / len(xs), 2) if xs else None
    medias = [m for m in media_uf.values() if m is not None]
    rod = rodape(sen_base["ultimaAtualizacao"], coleta_ceap)
    paginas = ["index.html", "busca/index.html", "ranking/index.html",
               "deputados/index.html", "senadores/index.html",
               "emendas/index.html", "presidencia/index.html",
               "stf/index.html", "icp/index.html", "dados/index.html",
               "municipios/index.html", "alertas/index.html"]
    municipios = []
    for f in sorted(glob.glob(str(DADOS / "municipios/lista/??.json"))):
        municipios.extend(json.load(open(f, encoding="utf-8"))["municipios"])
    cob_mun = {}
    cob_path = DADOS / "municipios/siconfi/cobertura.json"
    if cob_path.exists():
        cob_mun = json.load(open(cob_path, encoding="utf-8"))
    alertas = {}
    al_path = DADOS / "pncp/alertas.json"
    if al_path.exists():
        alertas = json.load(open(al_path, encoding="utf-8"))
    cob_pncp = alertas.get("coberturaUfs") or {}
    ufs_pncp = sorted(u for u, c in cob_pncp.items() if c.get("status") == "coletado")
    n_alertas = sum((alertas.get("publicadosPorRegra") or {}).values())

    # ---------- índice de busca ----------
    indice = []
    for d in deputados:
        dep = ceap.get(str(d["id"]))
        indice.append({"nome": d["nome"], "partido": d.get("partido") or "", "uf": d["uf"],
                       "estado": UFS[d["uf"]], "casa": "Deputado federal",
                       "url": f"deputados/{slug_dep[d['id']]}/",
                       "cota": brl(dep["total"]) if dep else "não verificado"})
    for s in senadores:
        indice.append({"nome": s["nome"], "partido": s.get("partido") or "", "uf": s["uf"],
                       "estado": UFS[s["uf"]], "casa": "Senador",
                       "url": f"senadores/{slug_sen[s['id']]}/",
                       "cota": brl(s.get("cotaGastaAno"))})
    for m in municipios:
        indice.append({"nome": m["nome"], "partido": "", "uf": m["uf"],
                       "estado": UFS[m["uf"]], "casa": "Município",
                       "url": f"municipio/{m['uf'].lower()}-{m['slug']}/",
                       "detalhe": "camada básica: SICONFI, eleitos TSE 2024"})
    indice.sort(key=lambda p: p["nome"])
    SITE.mkdir(parents=True, exist_ok=True)
    capa_origem = Path(__file__).resolve().parent.parent / "assets" / "capa"
    if capa_origem.exists():
        destino_capa = SITE / "capa"; destino_capa.mkdir(exist_ok=True)
        for img in capa_origem.iterdir():
            if img.is_file():
                shutil.copyfile(img, destino_capa / img.name)
    (SITE / "busca-indice.js").write_text(
        "// Índice de busca gerado a partir dos dados coletados (sem servidor).\n"
        "// Troca por Pagefind prevista no workflow de publicação.\n"
        f"const INDICE_BUSCA = {json.dumps(indice, ensure_ascii=False)};\n", encoding="utf-8")

    # ---------- números da home (contadores, gráfico, top 25) ----------
    media_dep = round(total_ceap / len(dep_com), 2) if dep_com else None
    total_congresso = round(total_ceap + total_sen, 2)
    categorias = set()
    mensal = [0.0] * 12
    for dep in ceap.values():
        for c in dep.get("categorias") or []:
            categorias.add((c.get("categoria") or "").strip().rstrip(".").lower())
        for n in dep.get("notas") or []:
            d = str(n.get("data") or "")
            if len(d) >= 7 and d[:4] == "2026" and d[5:7].isdigit():
                mensal[int(d[5:7]) - 1] += n.get("valor") or 0
    for f in glob.glob(str(DADOS / "senado/notas/??.json")):
        for notas in json.load(open(f, encoding="utf-8"))["parlamentares"].values():
            for n in notas:
                d = str(n.get("data") or "")
                if len(d) >= 7 and d[:4] == "2026" and d[5:7].isdigit():
                    mensal[int(d[5:7]) - 1] += n.get("valor") or 0
    mensal = [round(v, 2) for v in mensal]
    teto_mes = max(mensal) or 1
    MESES_ROT = ["jan", "fev", "mar", "abr", "mai", "jun",
                 "jul", "ago", "set", "out", "nov", "dez"]
    colunas_mes = "".join(
        f'<div class="mes" title="{MESES_ROT[i]} de 2026: {brl(v)}">'
        f'<div class="val">{v/1e6:.1f} mi</div>'
        f'<div class="col" style="height:{max(1.5, v / teto_mes * 72):.1f}%"></div>'
        f'<div class="rot">{MESES_ROT[i]}</div></div>'
        for i, v in enumerate(mensal))
    todos = []
    for d in dep_com:
        todos.append((ceap[str(d["id"])]["total"], d["nome"], d.get("partido"), d["uf"],
                      d.get("foto"), f"deputados/{slug_dep[d['id']]}/", media_dep,
                      "Deputado federal"))
    for s_ in sen_com:
        todos.append((s_["cotaGastaAno"], s_["nome"], s_.get("partido"), s_["uf"],
                      s_.get("foto"), f"senadores/{slug_sen[s_['id']]}/", media_sen,
                      "Senador"))
    todos.sort(key=lambda x: -x[0])
    teto_top = todos[0][0] if todos else 1
    top25 = "".join(
        f'<a class="rank-linha" data-uf="{uf}" href="{url}">'
        f'<span class="pos">{i}</span>'
        + (f'<img src="{esc(foto)}" alt="" loading="lazy" '
           f'onerror="this.outerHTML=\'<span class=avatar-vazio></span>\'">' if foto
           else '<span class="avatar-vazio"></span>')
        + f'<span class="quem">{esc(nome)}<small>{esc(partido or "")} · {uf} · {cargo}</small>'
          f'<span class="barra"><i style="width:{max(2, valor / teto_top * 100):.1f}%"></i></span></span>'
          f'<span class="valor">{brl(valor)}<small>{valor / media:.2f}x a média da Casa '
          f'({brl(media)})</small></span></a>'
        for i, (valor, nome, partido, uf, foto, url, media, cargo)
        in enumerate(todos[:25], 1))
    contadores_html = (
        '<div class="contadores">'
        + contador(media_dep, f'<b>média por deputado</b> com cota coletada '
                   f'({len(dep_com)} de {len(deputados)})', "moeda")
        + contador(media_sen, f'<b>média por senador</b> com cota coletada '
                   f'({len(sen_com)} de {len(senadores)})', "moeda")
        + contador(len(categorias), '<b>categorias</b> de gasto na CEAP coletada')
        + contador(notas_ceap + notas_senado, '<b>notas</b> lidas uma a uma em 2026 '
                   '(Câmara + Senado)')
        + '</div>')

    # ---------- capa ----------
    blocos = "".join(
        f'<a class="bloco" style="grid-column:{BLOCOS[uf][0] + 1};grid-row:{BLOCOS[uf][1] + 1};'
        f'{cor_bloco(media_uf[uf], min(medias), max(medias))}" href="uf/{uf.lower()}/" '
        f'title="{UFS[uf]} — cota média dos senadores em 2026: {brl(media_uf[uf])}">'
        f'{uf}<small>{brl(media_uf[uf]).replace("R$ ", "")}</small></a>'
        for uf in sorted(UFS))
    grade = "".join(
        f'<a class="cartao uf{" destaque" if uf == "MS" else ""}" href="uf/{uf.lower()}/">'
        f'<div class="num">{uf}</div><div class="rot">{UFS[uf]}'
        + (' · <b>estado-modelo</b>' if uf == "MS" else "")
        + f'<br>{len(por_uf_dep[uf])} deputados federais · {len(por_uf_sen[uf])} senadores na base'
        f'<br>cota média dos senadores: {brl(media_uf[uf])}</div></a>'
        for uf in sorted(UFS))
    # Correção de rótulo da capa: suplentes/fora da lista em exercício que o
    # arquivo anual oficial traz, calculados da conferência da base (nunca
    # digitados). Sem suplentes na conferência, o bloco não aparece.
    suplentes_txt = ""
    conf_path = DADOS / "ceap/2026/conferencia.json"
    if conf_path.exists():
        fora = json.load(open(conf_path, encoding="utf-8")).get(
            "ceapForaDaListaEmExercicio") or []
        if fora:
            suplentes_txt = (
                f"<b>Correção de rótulo:</b> além dos {len(dep_com)} em exercício "
                f"com cota detalhada nesta página, o arquivo anual oficial traz "
                f"notas de {len(fora)} suplentes/fora da lista em exercício "
                f"({f'{sum(x['totalNotas'] for x in fora):,}'.replace(',', '.')} notas, "
                f"{brl(round(sum(x['total'] for x in fora), 2))}), registrados na "
                f"conferência da base. Eles ainda não têm ficha; entram com período "
                f"em exercício declarado, para o ranking não punir quem assumiu "
                f"depois.<br>")
    sem_cota_txt = (f' {len(sen_sem)} senador sem cota na base coletada '
                    f'({", ".join(s["nome"] + "/" + s["uf"] for s in sen_sem)}), '
                    f'como "não verificado" na ficha.' if sen_sem else "")
    capa = f"""
<section class="hero">
<picture class="hero-foto">
<source media="(max-width: 860px)" srcset="capa/cofre-aberto-celular.webp" type="image/webp">
<source srcset="capa/cofre-aberto-largo-2160.webp 2160w, capa/cofre-aberto-largo.webp 4320w" sizes="100vw" type="image/webp">
<img src="capa/cofre-aberto-1920.jpg" alt="Porta de cofre de banco aberta; dentro, gavetas de cofre, barras de ouro e maços de dinheiro" width="1920" height="1080" fetchpriority="high">
</picture>
<div class="hero-conteudo"><div class="hero-texto">
<p class="hero-eyebrow">Plataforma independente de transparência pública</p>
<h1>Fiscalize o dinheiro público do <em>Brasil inteiro</em></h1>
<p class="hero-numero-rot">Cota do Congresso em 2026, nota a nota</p>
<p class="hero-numero" data-contador="{total_congresso}" data-formato="moeda">{brl(total_congresso)}</p>
<p class="hero-lead">Cota de deputados e senadores nota a nota, emendas, os
{f'{len(municipios):,}'.replace(',', '.')} municípios e alertas de contratação, puxados das fontes
oficiais e conferidos sem ajuste.</p>
<div class="hero-btns">
<a class="btn-primary" href="deputados/">Abrir os deputados →</a>
<a class="btn-secondary" href="explore/">Explore além da cota</a>
</div>
<div class="hero-badge"><span class="ponto">●</span>
<span>Dados atualizados — {AGORA.strftime("%d/%m/%Y")}</span></div>
</div></div>
</section>
<p class="meta">Dinheiro público do Brasil inteiro, conferido na fonte oficial</p>
<h2>Quanto custa o Congresso, nota a nota</h2>
<p class="nota">Cota parlamentar de deputados federais e senadores em 2026, com as notas
lidas uma a uma, quem recebeu e a média da Casa ao lado. Divergência com a fonte fica
visível, sem ajuste. O que a base ainda não coletou entra como "não verificado", com o motivo.</p>
{contadores_html}
<p class="meta">Totais do recorte coletado: Senado {brl(total_sen)} ({len(sen_com)} senadores,
{f"{notas_senado:,}".replace(",", ".")} notas) · Câmara {brl(total_ceap)} ({len(dep_com)} deputados,
{f"{notas_ceap:,}".replace(",", ".")} notas).{sem_cota_txt}</p>
<h2>▆ Gasto mês a mês — 2026</h2>
<p class="nota">Soma das notas de deputados e senadores pela data da nota. Mês recente pode
subir com a defasagem de apresentação da fonte — é sinal de atenção, não queda comprovada.</p>
<div class="grafico-meses">{colunas_mes}</div>
<h2>▣ Ranking da cota — top 25 de 2026</h2>
<p class="nota">Deputados e senadores juntos, sempre com a média da própria Casa ao lado.
Clique num estado do mapa abaixo para filtrar; clique de novo para limpar.</p>
<div class="ranking-lista" id="top25">{top25}</div>
<p><a href="ranking/">Ranking completo, com filtros →</a> ·
<a href="deputados/">Todos os deputados</a> · <a href="senadores/">Todos os senadores</a></p>
<h2>🧭 Explore além da cota</h2>
<div class="grade">
<a class="cartao uf" href="comparar/"><div class="num">Comparar</div><div class="rot">dois parlamentares lado a lado: cota, categorias, emendas, patrimônio, equipe e passagens.</div></a>
<a class="cartao uf" href="panorama/"><div class="num">Panorama</div><div class="rot">Congresso inteiro, média por partido e fornecedores que atendem mais gabinetes.</div></a>
<a class="cartao uf" href="voos/"><div class="num">Passagens</div><div class="rot">passagens pagas pela cota, por parlamentar, com cobertura declarada.</div></a>
<a class="cartao uf" href="equipes/"><div class="num">Equipes</div><div class="rot">tamanho das equipes de gabinete, agregado e sem nome de servidor.</div></a>
<a class="cartao uf" href="favorecidos/"><div class="num">Favorecidos</div><div class="rot">quem mais recebeu de emendas, só CNPJ, com ficha por favorecido.</div></a>
<a class="cartao uf" href="cidades/"><div class="num">Minha cidade</div><div class="rot">emendas por município e página própria dos 5.570.</div></a>
<a class="cartao uf" href="executivo/"><div class="num">Executivo</div><div class="rot">cartão corporativo e viagens do governo, com o sigiloso declarado.</div></a>
<a class="cartao uf" href="quanto/"><div class="num">Em escala</div><div class="rot">o gasto da cota convertido em escala compreensível, com referência declarada.</div></a>
</div>
<h2>Buscar parlamentar</h2>
{busca_html("")}
<h2>Mapa: cota média dos senadores por estado</h2>
<p class="nota">Cada bloco é um estado; quanto mais dourado, maior a cota média dos senadores
daquele estado em 2026 (só senadores com cota coletada). Toque para abrir o painel do estado.
O teto da cota varia por estado, então a comparação é sinal de atenção, não irregularidade.</p>
<div class="mapa">{blocos}</div>
<h2 id="estados">Os 27 estados</h2>
<div class="grade">{grade}</div>
<div class="aviso"><b>Mato Grosso do Sul é o estado-modelo:</b> lá o Cofre já desce até
prefeituras, câmaras e cada vereador. Veja em
<a href="https://cofreabertoms.com.br" target="_blank" rel="noopener">cofreabertoms.com.br</a>.
Os outros estados entram em profundidade um a um, sem prometer cobertura que ainda não há.</div>
<h2>Municípios e alertas de contratação</h2>
<div class="grade">
<a class="cartao uf" href="municipios/"><div class="num">{f'{len(municipios):,}'.replace(',', '.')}</div><div class="rot">municípios
com página própria: receita, despesa, pessoal e limites do SICONFI e eleitos de 2024 do TSE.
Entrega do SICONFI coletada para {cob_mun.get("comEntregaRreo", 0)} até aqui; o restante entra
em rodízio e fica como "não verificado" com o motivo, nunca zero.</div></a>
<a class="cartao uf" href="alertas/"><div class="num">{n_alertas}</div><div class="rot">alertas PNCP
de regra objetiva publicados (dispensa acima do teto, possível fracionamento, sancionada
contratada, inexigibilidade em série), com cobertura declarada por estado
({", ".join(ufs_pncp) if ufs_pncp else "nenhum estado coletado ainda"}). Sinal de atenção,
nunca acusação.</div></a>
</div>
<h2>Emendas, Presidência, STF e conferência</h2>
<div class="grade">
<a class="cartao uf" href="emendas/"><div class="num">Emendas</div><div class="rot">emendas
parlamentares de 2026 no Brasil inteiro, por autor e destino, com empenhado, liquidado e
pago separados. Bancada e comissão nunca são atribuídas a um parlamentar.</div></a>
<a class="cartao uf" href="presidencia/"><div class="num">Presidência</div><div class="rot">cartão
corporativo por presidente, orçamento, viagens e remuneração dos ministros, da fonte oficial.</div></a>
<a class="cartao uf" href="stf/"><div class="num">STF</div><div class="rot">remuneração dos
ministros e despesa com pessoal do tribunal, com o atraso da fonte declarado.</div></a>
<a class="cartao uf" href="icp/"><div class="num">ICP</div><div class="rot">nota de conferência
por base, com peso, cobertura, teto quando a conferência é parcial e divergências abertas
visíveis. Sem nota geral ainda.</div></a>
<a class="cartao uf" href="dados/"><div class="num">CSV</div><div class="rot">dados abertos
das bases publicadas em arquivo, CC BY 4.0 com citação da fonte, divergência em coluna
própria e nenhum CPF.</div></a>
</div>
<h2 id="cobertura">Cobertura e limites, declarados</h2>
<div class="aviso">
<b>O que já está coletado e conferido:</b> Senado nacional ({len(senadores)} senadores,
{f"{notas_senado:,}".replace(",", ".")} notas de 2026) e a CEAP dos {len(dep_com)} deputados de
{", ".join(sorted(ceap_ufs))} ({f"{notas_ceap:,}".replace(",", ".")} notas).<br>
{suplentes_txt}
<b>Não verificado por enquanto:</b> a cota dos demais deputados federais — {MOTIVO_CEAP_NACIONAL if len(ceap_ufs) >= 27 else MOTIVO_CEAP}<br>
<b>Também já entrou:</b> <a href="emendas/">emendas parlamentares nacionais</a> (etapas
separadas; indicado é "não verificado" porque o arquivo em massa da CGU não publica a
dotação por emenda), <a href="presidencia/">Presidência</a> e <a href="stf/">STF</a>
migrados da base já coletada, e o <a href="icp/">ICP por base</a> com a nota, a cobertura
e as divergências abertas de cada base — sem nota geral por enquanto.<br>
<b>V1.1 em coleta:</b> <a href="municipios/">municípios</a> (SICONFI coletado para
{cob_mun.get("comEntregaRreo", 0)} de {len(municipios)}; rodízio diário completa o restante,
sem entrega = "não verificado" com o bimestre faltante) e
<a href="alertas/">alertas PNCP</a> (cobertura por estado declarada na página; estado não
coletado é "não verificado", não zero contratação).
</div>
<script>(function(){{var blocos=document.querySelectorAll('.mapa .bloco');
var linhas=document.querySelectorAll('#top25 .rank-linha');var ativo=null;
blocos.forEach(function(b){{b.addEventListener('click',function(e){{
var uf=b.textContent.trim().slice(0,2);
if(ativo===uf){{ativo=null;b.classList.remove('selecionado');
linhas.forEach(function(l){{l.style.display=''}});return}}
e.preventDefault();ativo=uf;
blocos.forEach(function(x){{x.classList.remove('selecionado')}});
b.classList.add('selecionado');
linhas.forEach(function(l){{l.style.display=l.dataset.uf===uf?'':'none'}});
document.getElementById('top25').scrollIntoView({{behavior:'smooth',block:'start'}});
}})}})}})();</script>
"""
    (SITE / "index.html").write_text(
        pagina("Capa", capa, rod, ativo="capa").replace("</style>", CSS_EXTRA + "</style>"), encoding="utf-8")

    # ---------- busca ----------
    pasta = SITE / "busca"; pasta.mkdir(exist_ok=True)
    (pasta / "index.html").write_text(pagina(
        "Busca nacional",
        "<h1>Busca nacional</h1><p class='nota'>Deputados federais, senadores e municípios por "
        "nome, partido ou estado. Cota \"não verificado\" significa que a coleta daquela "
        "Casa/estado não consta na coleta mais recente da fonte — o motivo está na ficha.</p>" + busca_html("../"),
        rod, prefixo="../", ativo="busca").replace("</style>", CSS_EXTRA + "</style>"), encoding="utf-8")

    # ---------- painéis por UF ----------
    for uf in sorted(UFS):
        ss = sorted(por_uf_sen[uf], key=lambda s: -(s.get("cotaGastaAno") or -1))
        dd = sorted(por_uf_dep[uf], key=lambda d: d["nome"])
        xs = [s["cotaGastaAno"] for s in ss if s.get("cotaGastaAno") is not None]
        total_uf = round(sum(xs), 2) if xs else None
        linhas_sen = "".join(
            f'<tr><td><a href="../../senadores/{slug_sen[s["id"]]}/">{esc(s["nome"])}</a>'
            f' <span class="meta">{esc(s.get("partido") or "")}</span></td>'
            f'<td class="valor">{brl(s.get("cotaGastaAno"))}</td>'
            f'<td class="valor meta">{brl(media_sen)}</td></tr>' for s in ss)
        linhas_dep = "".join(
            f'<tr><td><a href="../../deputados/{slug_dep[d["id"]]}/">{esc(d["nome"])}</a>'
            f' <span class="meta">{esc(d.get("partido") or "")}</span></td>'
            f'<td class="valor">{brl(ceap[str(d["id"])]["total"]) if str(d["id"]) in ceap else "não verificado"}</td></tr>'
            for d in dd)
        dep_com_uf = [d for d in dd if str(d["id"]) in ceap]
        if dep_com_uf and len(dep_com_uf) == len(dd):
            bloco_dep = (f'<p class="nota">Cota detalhada coletada para os {len(dd)} deputados '
                         f'deste estado: {brl(round(sum(ceap[str(d["id"])]["total"] for d in dd), 2))} '
                         f'em {sum(ceap[str(d["id"])]["totalNotas"] for d in dd)} notas de 2026.</p>')
        elif dep_com_uf:
            bloco_dep = (f'<div class="aviso"><b>Cobertura parcial declarada:</b> cota detalhada '
                         f'coletada para {len(dep_com_uf)} de {len(dd)} deputados deste estado; '
                         f'os demais estão como "não verificado" — {MOTIVO_CEAP}</div>')
        else:
            bloco_dep = (f'<div class="aviso"><b>Não verificado:</b> a cota dos {len(dd)} deputados '
                         f'federais deste estado ainda não foi coletada nesta base — {MOTIVO_CEAP} '
                         f'As fichas já existem e entram completas com a coleta.</div>')
        modelo = ('<div class="aviso"><b>Estado-modelo do Cofre:</b> em Mato Grosso do Sul a '
                  'cobertura já desce a prefeituras, câmaras e cada vereador, em '
                  '<a href="https://cofreabertoms.com.br" target="_blank" rel="noopener">'
                  'cofreabertoms.com.br</a>.</div>' if uf == "MS" else "")
        corpo = f"""
<p class="meta"><a href="../../index.html">Capa</a> · Painel do estado</p>
<h1>{UFS[uf]} ({uf})</h1>
<div class="grade">
<div class="cartao"><div class="num">{len(ss)}</div><div class="rot">senadores na base coletada
({len(xs)} com cota de 2026)</div></div>
<div class="cartao"><div class="num">{brl(total_uf)}</div><div class="rot">cota dos senadores
do estado em 2026; média {brl(media_uf[uf])} por senador com cota</div></div>
<div class="cartao"><div class="num">{len(dd)}</div><div class="rot">deputados federais do estado
na base ({len(dep_com_uf)} com cota detalhada coletada)</div></div>
</div>
{modelo}
<h2>Senadores</h2>
<table><tr><th>Senador</th><th class="valor">Cota 2026</th><th class="valor">Média do Senado</th></tr>
{linhas_sen}</table>
<p class="nota">A média ao lado é a régua: {brl(media_sen)} por senador com cota coletada
({len(sen_com)} senadores). O teto da cota varia por estado; gasto acima da média é sinal de
atenção, não irregularidade.</p>
<h2>Deputados federais</h2>
{bloco_dep}
<table><tr><th>Deputado</th><th class="valor">Cota 2026</th></tr>{linhas_dep}</table>
<h2>Municípios</h2>
<p class="nota">{sum(1 for m in municipios if m["uf"] == uf)} municípios deste estado com
página própria na <a href="../../municipios/">camada básica nacional</a> (SICONFI e eleitos
de 2024); a cobertura de entrega por estado está declarada lá. Emendas destinadas ao estado,
governo estadual e assembleia ainda não entraram nesta base — entram nos próximos blocos,
sem número inventado até lá.</p>
"""
        pasta = SITE / "uf" / uf.lower(); pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "index.html").write_text(pagina(
            f"{UFS[uf]} ({uf})", corpo, rod, prefixo="../../", ativo="estados").replace(
            "</style>", CSS_EXTRA + "</style>"), encoding="utf-8")
        paginas.append(f"uf/{uf.lower()}/index.html")

    # ---------- ranking ----------
    def tabela_ranking(itens, media, rotulo_media):
        linhas = "".join(
            f'<tr><td>{i}</td><td><a href="../{url}">{esc(nome)}</a> '
            f'<span class="meta">{uf} · {esc(partido or "")}</span></td>'
            f'<td class="valor">{brl(valor)}</td><td class="valor meta">{brl(media)}</td>'
            f'<td class="valor">{valor / media:.2f}x</td></tr>'
            for i, (nome, uf, partido, url, valor) in enumerate(itens, 1))
        return (f'<table><tr><th>#</th><th>Parlamentar</th><th class="valor">Cota 2026</th>'
                f'<th class="valor">{rotulo_media}</th><th class="valor">Vezes a média</th></tr>'
                f'{linhas}</table>')

    rank_sen = sorted(
        ((s["nome"], s["uf"], s.get("partido"), f"senadores/{slug_sen[s['id']]}/",
          s["cotaGastaAno"]) for s in sen_com), key=lambda x: -x[4])
    if ceap_nacional:
        media_dep = round(total_ceap / len(dep_com), 2)
        rank_dep = sorted(
            ((d["nome"], d["uf"], d.get("partido"), f"deputados/{slug_dep[d['id']]}/",
              ceap[str(d["id"])]["total"]) for d in dep_com), key=lambda x: -x[4])
        bloco_dep_rank = ("<h2>Deputados federais</h2>"
                          + tabela_ranking(rank_dep, media_dep, "Média da Câmara"))
    else:
        bloco_dep_rank = f"""
<h2>Deputados federais</h2>
<div class="aviso"><b>Não verificado — sem ranking parcial disfarçado de nacional.</b>
A cota detalhada coletada cobre {len(dep_com)} deputados ({", ".join(sorted(ceap_ufs))}) de
{len(deputados)}. Ranking nacional de deputados só entra quando a coleta nacional da CEAP
rodar; o gerador já está pronto para isso. As fichas dos {len(dep_com)} com cota estão nos
<a href="../deputados/">deputados federais</a> e no <a href="../uf/ms/">painel de MS</a>.</div>"""
    sem_txt = (f' Fora do ranking, como "não verificado": '
               f'{", ".join(s["nome"] + " (" + s["uf"] + ")" for s in sen_sem)}, sem cota na '
               f'base coletada.' if sen_sem else "")
    corpo_rank = f"""
<h1>Ranking da cota em 2026</h1>
<p class="nota">Quem mais usou a cota, sempre com a média da Casa ao lado e o período
declarado. Usar a cota é previsto em lei e o teto varia por estado: posição no ranking é
sinal de atenção para olhar as notas, não irregularidade. Toque no nome para ver nota a nota.</p>
<h2>Senadores</h2>
<p class="nota">{len(sen_com)} senadores com cota coletada de {len(senadores)} na base;
média de {brl(media_sen)}.{sem_txt}</p>
{tabela_ranking(rank_sen, media_sen, "Média do Senado")}
{bloco_dep_rank}
"""
    pasta = SITE / "ranking"; pasta.mkdir(exist_ok=True)
    (pasta / "index.html").write_text(pagina(
        "Ranking da cota 2026", corpo_rank, rod, prefixo="../", ativo="ranking").replace(
        "</style>", CSS_EXTRA + "</style>"), encoding="utf-8")

    # ---------- sitemap ----------
    for d in deputados:
        paginas.append(f"deputados/{slug_dep[d['id']]}/index.html")
    for s in senadores:
        paginas.append(f"senadores/{slug_sen[s['id']]}/index.html")
    for m in municipios:
        paginas.append(f"municipio/{m['uf'].lower()}-{m['slug']}/index.html")
    urls = "".join(f"<url><loc>{BASE_URL}{p.replace('index.html', '')}</loc>"
                   f"<lastmod>{AGORA.strftime('%Y-%m-%d')}</lastmod></url>\n" for p in paginas)
    (SITE / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + urls + "</urlset>\n", encoding="utf-8")

    print(f"capa + busca + ranking + {len(UFS)} UFs | senado {brl(total_sen)} "
          f"(média {brl(media_sen)}, {len(sen_com)}/{len(senadores)} com cota, "
          f"{notas_senado} notas) | deputados {len(deputados)} "
          f"({len(dep_com)} com CEAP de {sorted(ceap_ufs)}, {brl(total_ceap)}) | "
          f"índice de busca {len(indice)} | sitemap {len(paginas)} URLs")


if __name__ == "__main__":
    gerar()
