#!/usr/bin/env python3
"""Gera site/presidencia/index.html e site/stf/index.html.

Lê só dados/presidencia/{presidencia,resumo}.json e dados/stf/{stf,resumo}.json
(base migrada da coleta já conferida do Cofre Aberto MS; recoleta por
scripts/coletar_presidencia.py e scripts/coletar_stf.py). Número nenhum é
digitado à mão: tudo sai dos dados. Identidade aprovada: azul-marinho
#0B0D19/#121420, dourado #F4C841 (CSS de gerar_fichas.py).
Divergência/problema na fonte fica visível sem ajuste; o que a fonte não
publica entra como "não verificado" com motivo. Sem CPF.
Não edita capa, sitemap nem navegação — integração é do coordenador.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerar_fichas import AGORA, DADOS, SITE, brl, data_br, esc, pagina

CSS_EXTRA = """
.grade{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px;margin:18px 0}
.cartao{border:1px solid var(--line);border-radius:14px;padding:16px;background:var(--card)}
.cartao .num{font-size:24px;font-weight:900;color:var(--gold)}
.cartao .rot{color:var(--mut);font-size:14px;line-height:1.5;margin-top:4px}
table{width:100%;border-collapse:collapse;margin:10px 0 18px}
td,th{padding:8px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
td.valor,th.valor{text-align:right;white-space:nowrap}
.rolagem{overflow-x:auto}
"""

MESES = ["jan", "fev", "mar", "abr", "mai", "jun",
         "jul", "ago", "set", "out", "nov", "dez"]


def mes_br(ym):
    if not ym or len(str(ym)) < 7:
        return str(ym or "")
    return f"{MESES[int(str(ym)[5:7]) - 1]}/{str(ym)[:4]}"


def pct(parte, total):
    return f"{parte / total * 100:.1f}%".replace(".", ",") if total else "não verificado"


def tabela(cabecalho, linhas):
    th = "".join(f'<th class="{"valor" if i else ""}">{esc(c)}</th>'
                 for i, c in enumerate(cabecalho))
    trs = []
    for linha in linhas:
        trs.append("<tr>" + "".join(
            f'<td class="{"valor" if i else ""}">{c}</td>'
            for i, c in enumerate(linha)) + "</tr>")
    return f'<div class="rolagem"><table><tr>{th}</tr>{"".join(trs)}</table></div>'


def cartoes(itens):
    return '<div class="grade">' + "".join(
        f'<div class="cartao"><div class="num">{num}</div>'
        f'<div class="rot">{rot}</div></div>' for num, rot in itens) + "</div>"


def avisos(resumo):
    partes = []
    for d in resumo.get("divergenciasConhecidas") or []:
        partes.append(f'<div class="aviso"><b>Problema na fonte, sem ajuste:</b> '
                      f'{esc(d["descricao"])}.</div>')
    for motivo in resumo.get("naoVerificado") or []:
        partes.append(f'<p class="nota"><b>Não verificado:</b> {esc(motivo)}.</p>')
    return "".join(partes)


def rodape(resumo, fonte_txt):
    return (f'Fonte oficial: {esc(fonte_txt)}. Coleta de '
            f'{data_br(resumo["coletaOriginal"])} (America/Campo_Grande); '
            f'{esc(resumo.get("origemMigracao") or "")}. '
            f'Página gerada em {AGORA.strftime("%d/%m/%Y")} (America/Campo_Grande). '
            f'Conferência: {esc(resumo["conferencia"]["descricao"])}. '
            f'Divergência fica visível, sem tolerância; ausência de dado é '
            f'"não verificado" com motivo, nunca zero. Gasto alto é sinal de '
            f'atenção, não irregularidade.')


def pagina_extra(titulo, corpo, rodape_txt):
    html = pagina(titulo, corpo, rodape_txt, prefixo="../")
    return html.replace("</style>", CSS_EXTRA + "</style>", 1)


# ── Presidência ───────────────────────────────────────────────────────
def gerar_presidencia():
    d = json.load(open(DADOS / "presidencia/presidencia.json", encoding="utf-8"))
    resumo = json.load(open(DADOS / "presidencia/resumo.json", encoding="utf-8"))
    serie = d["cartao"]["serie"]
    por_pres = d["cartao"]["porPresidente"]
    atual = por_pres[-1]
    orc_atual = d["orcamento"][-1]
    viagens = d["viagens"]
    ano_viagens = sorted(viagens)[-1]
    v_atual = viagens[ano_viagens]["presidencia"]
    total_viagens_atual = round(v_atual["diarias"] + v_atual["passagens"]
                                + v_atual["outros"], 2)
    subsidio = d["subsidio"][-1]
    rem = d["remuneracao"]

    partes = [
        '<p class="meta">Presidência da República · <a href="../stf/">Supremo '
        'Tribunal Federal</a></p>',
        "<h1>Presidência da República: cartão, viagens, orçamento e ministros</h1>",
        f'<p class="nota">Cartão de pagamento da Presidência e da Vice-Presidência '
        f'mês a mês de {mes_br(serie[0]["mes"])} a {mes_br(serie[-1]["mes"])} '
        f'({len(serie)} meses), orçamento e viagens do mandato atual e remuneração '
        f'dos ministros, tudo do Portal da Transparência do Governo Federal (CGU). '
        f'Coleta de {data_br(resumo["coletaOriginal"])}.</p>',
        cartoes([
            (brl(atual["total"]),
             f'cartão da Presidência no mandato atual '
             f'({mes_br(atual["de"])} a {mes_br(atual["ate"])}, {atual["meses"]} meses); '
             f'{pct(atual["sigiloso"], atual["total"])} sigiloso, sem favorecido publicado'),
            (brl(atual["mediaMensal"]), "média mensal do cartão no mandato atual"),
            (brl(orc_atual["realizado"]),
             f'orçamento realizado da Presidência em {orc_atual["ano"]} '
             f'(empenhado: {brl(orc_atual["empenhado"])})'),
            (brl(total_viagens_atual),
             f'viagens a serviço da Presidência em {ano_viagens} '
             f'({v_atual["viagens"]} viagens: diárias, passagens e outros)'),
            (brl(subsidio["valor"]),
             f'subsídio mensal do presidente, do vice e dos ministros '
             f'desde {data_br(subsidio["desde"])} (decreto legislativo)'),
        ]),
        avisos(resumo),
        "<h2>Cartão corporativo por presidente</h2>",
        '<p class="nota">A parte sigilosa é publicada só como valor agregado, sem '
        'quem recebeu. Comparar mandatos exige olhar meses e média mensal, não só '
        'o total. Gasto alto é sinal de atenção, não irregularidade.</p>',
        tabela(["Presidente", "Período", "Total", "Sigiloso", "Média mensal", "Vice"],
               [[f'<b>{esc(p["presidente"])}</b>',
                 f'{mes_br(p["de"])} a {mes_br(p["ate"])} ({p["meses"]} meses)',
                 brl(p["total"]),
                 f'{brl(p["sigiloso"])} ({pct(p["sigiloso"], p["total"])})',
                 brl(p["mediaMensal"]), brl(p["vice"])] for p in por_pres]),
        f'<h2>Cartão mês a mês (últimos 12 meses publicados)</h2>',
        tabela(["Mês", "Presidência", "Sigiloso", "Vice"],
               [[mes_br(s["mes"]), brl(s["pr"]),
                 f'{brl(s["prSig"])} ({pct(s["prSig"], s["pr"])})', brl(s["vice"])]
                for s in serie[-12:]]),
        f'<h2>Para onde foi o cartão não sigiloso no mandato atual</h2>',
        '<p class="nota">Unidades gestoras do total (inclui a parte sigilosa) e '
        'maiores favorecidos identificados na fonte. O restante sigiloso não tem '
        'favorecido publicado: não verificado.</p>',
        tabela(["Unidade gestora", "Valor no mandato"],
               [[esc(u["unidade"]), brl(u["valor"])] for u in atual["unidades"]]),
        tabela(["Favorecido identificado", "Transações", "Valor"],
               [[esc(f["nome"]), str(f["transacoes"]), brl(f["valor"])]
                for f in atual["favorecidos"][:10]]),
        "<h2>Orçamento da Presidência</h2>",
        '<p class="nota">Empenhado não é pago; realizado é o executado no ano. '
        'Inversões financeiras (empréstimos de fundos geridos pela Presidência) '
        'ficam fora do total de funcionamento e aparecem separadas.</p>',
        tabela(["Ano", "Orçamento atualizado", "Empenhado", "Realizado",
                "Financeiro realizado (fora do total)"],
               [[str(o["ano"]), brl(o["atualizado"]), brl(o["empenhado"]),
                 brl(o["realizado"]), brl(o["financeiro"]["realizado"])]
                for o in d["orcamento"]]),
        f'<h2>Órgãos em {orc_atual["ano"]}</h2>',
        tabela(["Órgão", "Empenhado", "Realizado"],
               [[esc(o["nome"]), brl(o["empenhado"]), brl(o["realizado"])]
                for o in orc_atual["orgaos"]]),
        "<h2>Viagens a serviço da Presidência</h2>",
        tabela(["Ano", "Viagens", "Diárias", "Passagens", "Outros (líquido de devolução)", "Total"],
               [[ano, str(viagens[ano]["presidencia"]["viagens"]),
                 brl(viagens[ano]["presidencia"]["diarias"]),
                 brl(viagens[ano]["presidencia"]["passagens"]),
                 brl(viagens[ano]["presidencia"]["outros"]),
                 brl(round(viagens[ano]["presidencia"]["diarias"]
                           + viagens[ano]["presidencia"]["passagens"]
                           + viagens[ano]["presidencia"]["outros"], 2))]
                for ano in sorted(viagens)]),
        f'<h2>Ministros que mais viajaram em {ano_viagens}</h2>',
        tabela(["Ministro", "Viagens", "Total (diárias + passagens + outros)"],
               [[esc(m["nome"]), str(m["viagens"]), brl(m["total"])]
                for m in viagens[ano_viagens]["ministros"][:10]]),
        f'<h2>Remuneração dos ministros em {esc(rem["mes"])}</h2>',
        f'<p class="nota">{len(rem["ministros"])} ministros na folha SIAPE do mês. '
        f'Bruto acima do subsídio pode incluir verbas eventuais, férias e '
        f'gratificação natalina do mês; o abate-teto corta o que passa do teto. '
        f'Um mês isolado não é o salário típico — sinal de atenção pede a série.</p>',
        tabela(["Ministro", "Órgão", "Bruto", "Eventuais", "Abate-teto", "Líquido"],
               [[esc(m["nome"]), esc(m["orgao"]), brl(m["bruto"]),
                 brl(m["eventuais"]), brl(m["abateTeto"]), brl(m["liquido"])]
                for m in rem["ministros"]]),
        f'<p class="nota">Fonte oficial: <a href="{esc(resumo["fonteUrl"])}" '
        f'target="_blank" rel="noopener">Portal da Transparência — download de '
        f'dados (CGU)</a>. Dados compilados em '
        f'<code>dados/presidencia/presidencia.json</code> e metadados em '
        f'<code>dados/presidencia/resumo.json</code>.</p>',
    ]
    pasta = SITE / "presidencia"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "index.html").write_text(
        pagina_extra("Presidência da República", "".join(partes),
                     rodape(resumo, d["fonte"])), encoding="utf-8")
    return atual, len(serie)


# ── STF ───────────────────────────────────────────────────────────────
def gerar_stf():
    d = json.load(open(DADOS / "stf/stf.json", encoding="utf-8"))
    resumo = json.load(open(DADOS / "stf/resumo.json", encoding="utf-8"))
    rem = d["remuneracao"]
    ministros = rem["ministros"]
    ultimo = rem["ultimoMes"]
    pessoal = d["pessoal"]
    ultimo_pessoal = next(c for c in pessoal["comparacao"]
                          if c["tribunal"] == "Supremo Tribunal Federal")

    partes = [
        '<p class="meta">Supremo Tribunal Federal · <a href="../presidencia/">'
        'Presidência da República</a></p>',
        "<h1>STF: contracheque dos ministros e despesa com pessoal</h1>",
        f'<p class="nota">Contracheque de cada ministro de {mes_br(rem["de"])} a '
        f'{mes_br(rem["ate"])} (DadosJusBr, a partir do que o STF publica) e '
        f'despesa com pessoal do tribunal por quadrimestre (Tesouro Nacional — '
        f'SICONFI, Relatório de Gestão Fiscal). Coleta de '
        f'{data_br(resumo["coletaOriginal"])}.</p>',
        cartoes([
            (brl(d["subsidio"]), "subsídio mensal de ministro do STF (teto do funcionalismo)"),
            (str(len(ultimo["ministros"])),
             f'ministros no último contracheque publicado ({mes_br(ultimo["mes"])})'),
            (brl(ultimo_pessoal["bruta"]),
             f'despesa bruta com pessoal nos 12 meses até {esc(pessoal["ultimo"])} '
             f'(ativos e inativos/pensionistas)'),
            (pct(ultimo_pessoal["pctRCL"], 1),
             "despesa total com pessoal sobre a receita corrente líquida (LRF)"),
        ]),
        avisos(resumo),
        f'<h2>Contracheque no período ({mes_br(rem["de"])} a {mes_br(rem["ate"])})</h2>',
        '<p class="nota">Bruto = subsídio e vantagens fixas + outras verbas '
        '(férias, gratificação natalina, auxílios, indenizações, exercícios '
        'anteriores). Mês com férias ou 13º infla o bruto: o maior mês de cada '
        'ministro está ao lado. Gasto alto é sinal de atenção, não irregularidade.</p>',
        tabela(["Ministro", "Meses", "Bruto no período", "Líquido no período",
                "Maior bruto mensal"],
               [[f'<b>{esc(m["nome"])}</b>', str(m["meses"]),
                 brl(round(m["base"] + m["outras"], 2)), brl(m["liquido"]),
                 f'{brl(m["maiorBruto"])} ({mes_br(m["maiorMes"])})']
                for m in ministros]),
        f'<h2>Último mês publicado: {mes_br(ultimo["mes"])}</h2>',
        tabela(["Ministro", "Base", "Outras verbas", "Descontos", "Líquido"],
               [[esc(m["nome"]), brl(m["base"]), brl(m["outras"]),
                 brl(m["descontos"]), brl(m["liquido"])]
                for m in ultimo["ministros"]]),
        "<h2>Despesa com pessoal do STF (12 meses, por quadrimestre)</h2>",
        tabela(["Período", "Bruta", "Ativos", "Inativos e pensionistas",
                "Total (LRF)", "% da RCL"],
               [[esc(x["periodo"]), brl(x["bruta"]), brl(x["ativos"]),
                 brl(x["inativos"]), brl(x["dtp"]), pct(x["pctRCL"], 1)]
                for x in pessoal["serie"]]),
        f'<h2>Tribunais superiores em {esc(pessoal["ultimo"])} (mesma conta)</h2>',
        tabela(["Tribunal", "Bruta (12 meses)", "Ativos", "Inativos e pensionistas", "% da RCL"],
               [[esc(c["tribunal"]), brl(c["bruta"]), brl(c["ativos"]),
                 brl(c["inativos"]), pct(c["pctRCL"], 1)]
                for c in pessoal["comparacao"]]),
        f'<p class="nota">Fontes oficiais: {esc(d["fontes"]["remuneracao"])}; '
        f'{esc(d["fontes"]["pessoal"])}. Dados compilados em '
        f'<code>dados/stf/stf.json</code> e metadados em '
        f'<code>dados/stf/resumo.json</code>.</p>',
    ]
    pasta = SITE / "stf"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "index.html").write_text(
        pagina_extra("Supremo Tribunal Federal", "".join(partes),
                     rodape(resumo, "DadosJusBr (contracheques publicados pelo STF) "
                                    "e Tesouro Nacional — SICONFI")), encoding="utf-8")
    return len(ministros), rem["ate"]


if __name__ == "__main__":
    atual, meses = gerar_presidencia()
    n_min, ate = gerar_stf()
    print(f"presidencia: cartão {meses} meses, mandato atual {brl(atual['total'])} | "
          f"stf: {n_min} ministros, contracheques até {ate}")
