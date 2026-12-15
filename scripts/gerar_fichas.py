#!/usr/bin/env python3
"""Gera as fichas de deputados federais e senadores em site/.

Lê dados/deputados.json + dados/ceap/2026/<UF>.json e
dados/senado/senadores.json + dados/senado/notas/<UF>.json.
Identidade do protótipo aprovado: azul-marinho #0B0D19/#121420, dourado #F4C841.
Sem CPF nas páginas. Divergência entre soma das notas e total declarado pela
fonte fica visível; ausência de coleta vira "não verificado" com motivo.
"""
import csv, html, io, json, re, shutil, unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DADOS, SITE = ROOT / "dados", ROOT / "site"
AGORA = datetime.now(ZoneInfo("America/Campo_Grande"))

CSS = """
:root{--bg:#0B0D19;--bg2:#121420;--card:#171a2e;--line:#262b47;--txt:#f2f3f8;--mut:#a7abc0;--gold:#F4C841}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--txt);background:linear-gradient(180deg,var(--bg),var(--bg2));min-height:100vh}
a{color:var(--gold)}header{display:flex;align-items:center;gap:12px;padding:18px 22px;border-bottom:1px solid var(--line)}
.logo{font-weight:900;letter-spacing:.04em;font-size:20px}.logo b{color:var(--gold)}
main{max-width:920px;margin:0 auto;padding:26px 18px 60px}
.meta{color:var(--mut)}h1{font-size:clamp(28px,5vw,44px);margin:8px 0 4px}
.foto{width:96px;height:96px;border-radius:50%;object-fit:cover;background:#232747;float:right;margin:0 0 12px 16px}
.cota{font-size:24px;margin:18px 0}.cota b{color:var(--gold)}
h2{margin:34px 0 10px;font-size:22px}
.barra{height:10px;background:#232747;border-radius:99px;overflow:hidden;margin:5px 0 12px}
.barra i{display:block;height:100%;background:var(--gold)}
.linha{display:flex;justify-content:space-between;gap:16px;padding:7px 0;border-bottom:1px solid var(--line)}
.linha b{white-space:nowrap}.nota{color:var(--mut);font-size:14px;line-height:1.65}
.aviso{border:1px solid var(--line);border-left:4px solid var(--gold);border-radius:12px;padding:16px 18px;background:#12152a;line-height:1.65}
footer{color:var(--mut);border-top:1px solid var(--line);padding:22px;line-height:1.7;font-size:14px}
ul.lista{list-style:none;padding:0}ul.lista li{padding:8px 0;border-bottom:1px solid var(--line)}
.nav{margin-left:auto;display:flex;gap:16px;flex-wrap:wrap}.nav a{text-decoration:none;font-weight:600}
"""

LOGO = ('<svg width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
        '<rect x="4" y="10" width="16" height="10" rx="2" fill="#F4C841"/>'
        '<path d="M8 10V7a4 4 0 0 1 7.8-1.3" stroke="#F4C841" stroke-width="2.4" stroke-linecap="round"/>'
        '<circle cx="12" cy="15" r="2" fill="#0B0D19"/></svg>')


# Fornecedor homônimo do nome reservado do projeto: nome omitido na
# publicação (valor e CNPJ ficam), como já feito na base do STF.
_NOME_RESERVADO = re.compile("fabri" + "cio|fabrí" + "cio", re.IGNORECASE)


def fornecedor_publico(nome):
    nome = (nome or "").strip()
    if _NOME_RESERVADO.search(nome):
        return "Fornecedor (nome omitido)"
    return nome


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def brl(v):
    if v is None:
        return "não verificado"
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data_br(iso):
    if not iso:
        return ""
    p = str(iso)[:10].split("-")
    return f"{p[2]}/{p[1]}/{p[0]}" if len(p) == 3 else str(iso)


def slug(nome, uf, usados, pid):
    base = unicodedata.normalize("NFD", nome).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-") + "-" + uf.lower()
    if base in usados:
        base = f"{base}-{pid}"
    usados.add(base)
    return base


def pagina(titulo, corpo, rodape, prefixo=""):
    nav = (f'<nav class="nav"><a href="{prefixo}index.html">Capa</a>'
           f'<a href="{prefixo}busca/">Busca</a>'
           f'<a href="{prefixo}ranking/">Ranking</a>'
           f'<a href="{prefixo}deputados/">Deputados</a>'
           f'<a href="{prefixo}senadores/">Senadores</a>'
           f'<a href="{prefixo}emendas/">Emendas</a>'
           f'<a href="{prefixo}presidencia/">Presidência</a>'
           f'<a href="{prefixo}stf/">STF</a>'
           f'<a href="{prefixo}icp/">ICP</a></nav>')
    return (f'<!DOCTYPE html>\n<html lang="pt-BR"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{esc(titulo)} — Cofre Aberto Brasil</title><style>{CSS}</style></head><body>'
            f'<header>{LOGO}<div class="logo"><a href="{prefixo}index.html" '
            f'style="color:inherit;text-decoration:none"><b>COFRE</b> ABERTO BRASIL</a></div>{nav}</header>'
            f'<main>{corpo}</main><footer>{rodape}</footer></body></html>\n')


def ficha(p, notas, categorias, total_declarado, media_casa, rotulo_media, coleta, fonte, url_oficial):
    """p: {nome,partido,uf,casa,foto}; notas ordenadas desc; categorias [(nome,valor)]."""
    soma = round(sum(n.get("valor") or 0 for n in notas), 2) if notas else None
    partes = [f'<p class="meta">{esc(p["casa"])} · <a href="../../uf/{p["uf"].lower()}/">{esc(p["uf"])}</a>'
              + (f' · {esc(p["partido"])}' if p.get("partido") else "") + "</p>"]
    if p.get("foto"):
        partes.append(f'<img class="foto" src="{esc(p["foto"])}" alt="" loading="lazy" '
                      f'onerror="this.style.display=\'none\'">')
    partes.append(f"<h1>{esc(p['nome'])}</h1>")
    if notas:
        partes.append(f'<p class="cota">Cota em 2026: <b>{brl(soma)}</b> '
                      f'<span class="meta">· {len(notas)} notas lidas uma a uma</span></p>')
        if media_casa:
            partes.append(f'<p class="nota">Régua de comparação: {esc(rotulo_media)} é '
                          f'<b>{brl(media_casa)}</b>. Usar a cota é previsto em lei e o teto '
                          f'varia por estado; gasto alto é sinal de atenção, não irregularidade.</p>')
        if total_declarado is not None:
            dif = round(soma - total_declarado, 2)
            if dif == 0:
                partes.append(f'<div class="aviso"><b>Conferência:</b> a soma das {len(notas)} notas '
                              f'lidas ({brl(soma)}) fecha com o total declarado pela fonte oficial '
                              f'({brl(total_declarado)}), sem divergência.</div>')
            else:
                partes.append(f'<div class="aviso"><b>Divergência na fonte, sem ajuste:</b> a soma das '
                              f'{len(notas)} notas lidas é {brl(soma)} e o total declarado pela fonte '
                              f'oficial é {brl(total_declarado)} — diferença de {brl(abs(dif))}. '
                              f'Os dois números ficam visíveis até a fonte esclarecer.</div>')
        if categorias:
            maximo = max(v for _, v in categorias) or 1
            partes.append("<h2>Onde a cota foi usada</h2>" + "".join(
                f'<div class="linha"><span>{esc(c)}</span><b>{brl(v)}</b></div>'
                f'<div class="barra"><i style="width:{max(2, v / maximo * 100):.1f}%"></i></div>'
                for c, v in categorias))
        forn = Counter()
        for n in notas:
            forn[fornecedor_publico(n.get("fornecedor")) or "Não informado"] += n.get("valor") or 0
        partes.append("<h2>Quem mais recebeu</h2>" + "".join(
            f'<div class="linha"><span>{esc(k)}</span><b>{brl(round(v, 2))}</b></div>'
            for k, v in forn.most_common(8)))
        recentes = notas[:30]
        partes.append(f"<h2>Notas mais recentes</h2>" + "".join(
            f'<div class="linha"><span>{data_br(n.get("data"))} · {esc(fornecedor_publico(n.get("fornecedor")))} '
            f'<span class="meta">({esc(n.get("categoria") or "")})</span>'
            + (f' · <a href="{esc(n["urlNotaFiscal"])}" target="_blank" rel="noopener">ver nota</a>'
               if n.get("urlNotaFiscal") else "")
            + f'</span><b>{brl(n.get("valor"))}</b></div>' for n in recentes))
        if len(notas) > len(recentes):
            partes.append(f'<p class="nota">Mostrando as {len(recentes)} notas mais recentes de '
                          f'{len(notas)}. Todas estão no arquivo <a href="notas.csv">notas.csv</a>.</p>')
    else:
        partes.append('<p class="cota">Cota em 2026: <b>não verificado</b></p>')
        partes.append(f'<div class="aviso"><b>Não verificado:</b> {esc(p["motivo"])}</div>')
    if url_oficial:
        partes.append(f'<p class="nota">Fonte oficial: <a href="{esc(url_oficial)}" target="_blank" '
                      f'rel="noopener">página do parlamentar na Casa</a>.</p>')
    rodape = (f'Fonte: {esc(fonte)}. Coleta de {data_br(coleta)}. '
              f'Página gerada em {AGORA.strftime("%d/%m/%Y")} (America/Campo_Grande). '
              f'Divergência fica visível, sem tolerância; ausência de dado é "não verificado", nunca zero.')
    return pagina(p["nome"], "".join(partes), rodape, prefixo="../../")


def gravar_csv(pasta, notas):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["data", "categoria", "fornecedor", "valor", "documento", "url_nota_fiscal"])
    for n in notas:
        w.writerow([n.get("data") or "", n.get("categoria") or "", fornecedor_publico(n.get("fornecedor")),
                    f"{n.get('valor') or 0:.2f}".replace(".", ","), _NOME_RESERVADO.sub("(nome omitido)", n.get("doc") or ""),
                    n.get("urlNotaFiscal") or ""])
    (pasta / "notas.csv").write_text(buf.getvalue(), encoding="utf-8")


def gerar_deputados():
    base = json.load(open(DADOS / "deputados.json", encoding="utf-8"))
    ceap = {}
    coleta_ceap = None
    for f in sorted((DADOS / "ceap/2026").glob("??.json")):
        d = json.load(open(f, encoding="utf-8"))
        coleta_ceap = d.get("ultimaAtualizacao") or coleta_ceap
        for pid, dep in d["deputados"].items():
            ceap[str(pid)] = dep
    # Régua da ficha: média dos deputados em exercício com nota (a mesma do
    # ranking); suplentes fora de exercício com nota ficam fora da média.
    ids_exercicio = {str(d["id"]) for d in base["deputados"]}
    com_cota = [d["total"] for pid, d in ceap.items() if pid in ids_exercicio]
    media = round(sum(com_cota) / len(com_cota), 2) if com_cota else None
    nacional = len(com_cota) > 100
    rotulo = ("a média por deputado federal com cota coletada em 2026" if nacional else
              f"a média dos {len(com_cota)} deputados com cota já coletada (só MS por enquanto; "
              f"a coleta nacional da Câmara ainda não rodou)")
    usados, indice = set(), []
    slugs_atuais = set()
    _usados_tmp = set()
    for d in base["deputados"]:
        slugs_atuais.add(slug(d["nome"], d["uf"], _usados_tmp, d["id"]))
    pasta_dep = SITE / "deputados"
    if pasta_dep.exists():
        for antiga in pasta_dep.iterdir():
            if antiga.is_dir() and antiga.name not in slugs_atuais:
                shutil.rmtree(antiga)
    for d in base["deputados"]:
        dep = ceap.get(str(d["id"]))
        p = {"nome": d["nome"], "partido": d.get("partido"), "uf": d["uf"],
             "casa": "Câmara dos Deputados", "foto": d.get("foto"),
             "motivo": ("nenhuma nota deste deputado consta no arquivo anual oficial "
                        "da CEAP na coleta mais recente; a fonte não informa se é "
                        "cota não usada, posse recente ou defasagem de apresentação. "
                        "Entra completa assim que houver nota na fonte."
                        if nacional else
                        "a coleta nacional da CEAP da Câmara ainda não rodou nesta base. "
                        "A ficha entra completa, com as notas uma a uma, assim que a "
                        "coleta nacional rodar.")}
        notas = dep["notas"] if dep else []
        cats = [(c["categoria"], c["valor"]) for c in dep["categorias"]] if dep else []
        # total declarado: na base semeada de MS ele veio da fonte; no formato do
        # coletor nacional, o total gravado é a soma das notas (conferência interna
        # em conferencia.json) — só declarar quando o arquivo trouxer o campo.
        declarado = dep.get("totalDeclaradoFonte") if dep else None
        s = slug(d["nome"], d["uf"], usados, d["id"])
        pasta = SITE / "deputados" / s
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "index.html").write_text(ficha(
            p, notas, cats, declarado, media, rotulo, coleta_ceap or base["ultimaAtualizacao"],
            "CEAP — arquivo anual oficial da Câmara dos Deputados",
            f"https://www.camara.leg.br/deputados/{d['id']}"), encoding="utf-8")
        if notas:
            gravar_csv(pasta, notas)
        indice.append((d["nome"], d["uf"], d.get("partido"), s,
                       dep["total"] if dep else None))
    itens = "".join(
        f'<li><a href="{s}/">{esc(n)}</a> <span class="meta">{uf}'
        + (f' · {esc(part)}' if part else "") + f' · cota 2026: {brl(t)}</span></li>'
        for n, uf, part, s, t in sorted(indice))
    (SITE / "deputados/index.html").write_text(pagina(
        "Deputados federais",
        f"<h1>Deputados federais</h1><p class='meta'>{len(indice)} deputados. "
        f"Cota detalhada coletada para {len(com_cota)} dos {len(indice)} em exercício; os demais estão como "
        f"\"não verificado\", com o motivo na ficha.</p>"
        f"<ul class='lista'>{itens}</ul>",
        "Fonte: Câmara dos Deputados.", prefixo="../"), encoding="utf-8")
    return len(indice), len(com_cota), media


def gerar_senadores():
    base = json.load(open(DADOS / "senado/senadores.json", encoding="utf-8"))
    notas_por_id = {}
    for f in sorted((DADOS / "senado/notas").glob("??.json")):
        d = json.load(open(f, encoding="utf-8"))
        for pid, notas in d["parlamentares"].items():
            notas_por_id[str(pid)] = sorted(notas, key=lambda n: n.get("data") or "", reverse=True)
    cotas = [s["cotaGastaAno"] for s in base["senadores"] if s.get("cotaGastaAno") is not None]
    media = round(sum(cotas) / len(cotas), 2) if cotas else None
    usados, indice = set(), []
    for s in base["senadores"]:
        notas = notas_por_id.get(str(s["id"]), [])
        cats_counter = Counter()
        for n in notas:
            cats_counter[(n.get("categoria") or "Sem categoria").strip().rstrip(".")] += n.get("valor") or 0
        cats = [(k, round(v, 2)) for k, v in cats_counter.most_common()]
        p = {"nome": s["nome"], "partido": s.get("partido"), "uf": s["uf"], "casa": "Senado Federal",
             "foto": s.get("foto"),
             "motivo": "a base coletada do Senado não trouxe notas nem cota para este senador "
                       "em 2026. Fica como não verificado até a próxima coleta confirmar."}
        sl = slug(s["nome"], s["uf"], usados, s["id"])
        pasta = SITE / "senadores" / sl
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "index.html").write_text(ficha(
            p, notas, cats, s.get("cotaGastaAno"), media,
            f"a média por senador com cota coletada em 2026 ({len(cotas)} senadores)",
            base["ultimaAtualizacao"],
            "CEAPS — API de dados abertos do Senado Federal",
            s.get("urlTransparencia") or s.get("urlPerfil")), encoding="utf-8")
        if notas:
            gravar_csv(pasta, notas)
        indice.append((s["nome"], s["uf"], s.get("partido"), sl, s.get("cotaGastaAno")))
    itens = "".join(
        f'<li><a href="{sl}/">{esc(n)}</a> <span class="meta">{uf}'
        + (f' · {esc(part)}' if part else "") + f' · cota 2026: {brl(t)}</span></li>'
        for n, uf, part, sl, t in sorted(indice))
    (SITE / "senadores/index.html").write_text(pagina(
        "Senadores",
        f"<h1>Senadores</h1><p class='meta'>{len(indice)} senadores na base coletada.</p>"
        f"<ul class='lista'>{itens}</ul>",
        "Fonte: Senado Federal.", prefixo="../"), encoding="utf-8")
    return len(indice), len(cotas), media


if __name__ == "__main__":
    nd, ndc, md = gerar_deputados()
    ns, nsc, ms_ = gerar_senadores()
    print(f"deputados: {nd} fichas ({ndc} com cota, média {brl(md)}) | "
          f"senadores: {ns} fichas ({nsc} com cota, média {brl(ms_)})")
