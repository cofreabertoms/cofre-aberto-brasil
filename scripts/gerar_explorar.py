#!/usr/bin/env python3
"""Gera as páginas de exploração do Cofre Aberto Brasil em site/.

Páginas: explore/ (hub), sobre/, duvidas/, salarios/, quanto/, roleta/,
estaduais/, executivo/, viagens-gov/, favorecidos/, favorecido/<cnpj>/ e
cidades/. Lê só dados locais já coletados (presidencia, stf, emendas,
municipios, ceap, senado, icp); o que a base local não tem entra como
"não verificado" com o motivo, nunca como zero nem como estimativa
disfarçada. Layout/menu vêm de scripts/layout.py (fonte única); aqui fica
só o CSS de conteúdo destas páginas. Sem CPF, sem nome de servidor ou de
sócio, pessoa física só em agregado sem nome, alerta sempre como
"sinal de atenção". Não edita capa nem sitemap: a integração é do
coordenador.

Uso: python3 scripts/gerar_explorar.py
"""
import glob
import json
import re
import statistics
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
DADOS, SITE = RAIZ / "dados", RAIZ / "site"
TZ = ZoneInfo("America/Campo_Grande")
AGORA = datetime.now(TZ)

sys.path.insert(0, str(RAIZ / "scripts"))
from layout import esc, pagina  # noqa: E402

# Homônimo do nome reservado do projeto: nome omitido na publicação
# (valor e CNPJ ficam), como já feito nas fichas e na base do STF.
_NOME_RESERVADO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)

CSS_EXTRA = """
.grade{grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}
a.cartao{display:block;text-decoration:none;color:var(--ink)}
a.cartao:hover{border-color:var(--accent)}
.cartao .titulo{font-family:Sora,Inter,sans-serif;font-weight:700;font-size:1rem}
.busca-linha{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0}
.busca-linha input,.busca-linha select{flex:1 1 220px;min-height:44px;
background:var(--surface-2);border:1px solid var(--border);
border-radius:var(--raio-1);color:var(--ink);font:inherit;padding:10px 12px}
button.acao{min-height:48px;padding:12px 22px;background:var(--accent);
color:#141005;border:none;border-radius:var(--raio-1);font:inherit;
font-weight:700;cursor:pointer}
button.acao:hover{filter:brightness(1.08)}
details{background:var(--surface-2);border:1px solid var(--border);
border-radius:var(--raio-2);padding:14px 18px;margin:10px 0}
summary{cursor:pointer;font-weight:600;color:var(--ink)}
.resultado{margin:18px 0}
.selo{display:inline-block;background:var(--accent-soft);color:var(--accent);
border-radius:99px;padding:2px 10px;font-size:.78rem;font-weight:700}
"""

UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG",
       "MS", "MT", "PA", "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR",
       "RS", "SC", "SE", "SP", "TO"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]


def carregar(relativo):
    caminho = DADOS / relativo
    if not caminho.exists():
        return None
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def brl(v):
    if v is None:
        return "não verificado"
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if v < 0 else ''}R$ {s}"


def num(v):
    if v is None:
        return "não verificado"
    return f"{v:,}".replace(",", ".")


def pct(parte, todo, casas=1):
    if not todo:
        return "não verificado"
    return f"{parte / todo * 100:.{casas}f}%".replace(".", ",")


def data_br(iso):
    if not iso:
        return "não verificado"
    p = str(iso)[:10].split("-")
    return f"{p[2]}/{p[1]}/{p[0]}" if len(p) == 3 else str(iso)


def mes_br(ym):
    if not ym or len(str(ym)) < 7:
        return str(ym or "não verificado")
    ano, mes = str(ym)[:4], int(str(ym)[5:7])
    return f"{MESES[mes - 1]}/{ano}" if 1 <= mes <= 12 else str(ym)


def nome_publico(nome):
    nome = (nome or "").strip()
    if _NOME_RESERVADO.search(nome):
        return "Favorecido (nome omitido)"
    return nome


def slug_parlamentar(nome, uf, usados, pid):
    """Mesma regra de scripts/gerar_fichas.py, para o link cair na ficha."""
    base = unicodedata.normalize("NFD", nome).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-") + "-" + uf.lower()
    if base in usados:
        base = f"{base}-{pid}"
    usados.add(base)
    return base


def gravar(relativo, titulo, corpo, rodape, ativo):
    """relativo: pasta sob site/ (ex.: 'sobre', 'favorecido/123')."""
    pasta = SITE / relativo
    pasta.mkdir(parents=True, exist_ok=True)
    prefixo = "../" * (relativo.count("/") + 1)
    html = pagina(titulo, f"<style>{CSS_EXTRA}</style>{corpo}", rodape,
                  prefixo=prefixo, ativo=ativo)
    (pasta / "index.html").write_text(html, encoding="utf-8")
    return f"{relativo}/"


def rodape_padrao(fonte):
    return (f"Fonte: {esc(fonte)}. Página gerada em {AGORA.strftime('%d/%m/%Y')} "
            "(America/Campo_Grande). Divergência fica visível, sem tolerância; "
            "ausência de dado é “não verificado” com motivo, nunca zero. "
            "Sinal de atenção não é acusação.")


def cartoes(itens):
    """itens: [(número já formatado, rótulo)]"""
    return '<div class="grade">' + "".join(
        f'<div class="cartao"><div class="num">{esc(n)}</div>'
        f'<div class="rot">{esc(r)}</div></div>' for n, r in itens) + "</div>"


def tabela(cabecalhos, linhas, valores=()):
    """valores: índices de coluna alinhados à direita."""
    th = "".join(f'<th class="valor">{esc(c)}</th>' if i in valores
                 else f"<th>{esc(c)}</th>" for i, c in enumerate(cabecalhos))
    trs = []
    for linha in linhas:
        tds = "".join(f'<td class="valor">{c}</td>' if i in valores
                      else f"<td>{c}</td>" for i, c in enumerate(linha))
        trs.append(f"<tr>{tds}</tr>")
    return (f'<div class="rolagem"><table><thead><tr>{th}</tr></thead>'
            f"<tbody>{''.join(trs)}</tbody></table></div>")


def aviso(texto_html):
    return f'<div class="aviso">{texto_html}</div>'


# ── bases locais ──────────────────────────────────────────────────────────

def parlamentares_com_cota():
    """Deputados em exercício com nota na CEAP + senadores com cota CEAPS.

    Devolve (lista, contexto) — lista com nome/casa/uf/partido/cota/url da
    ficha; contexto com totais da CEAP/CEAPS para as páginas de escala.
    """
    lista, ctx = [], {"ceap_total": None, "ceap_notas": None,
                      "ceap_com_nota": None, "ceap_exercicio": None,
                      "ceap_exercicio_total": None, "ceap_coleta": None,
                      "ceaps_total_declarado": None, "senadores_com_cota": None,
                      "senadores_total": None, "deputados_total": None}
    base_dep = carregar("deputados.json")
    conf = carregar("ceap/2026/conferencia.json")
    if conf:
        tot = conf.get("totaisNacionais") or {}
        ctx.update(ceap_total=tot.get("valor"), ceap_notas=tot.get("notas"),
                   ceap_com_nota=tot.get("deputadosComNota"),
                   ceap_coleta=conf.get("ultimaAtualizacao"))
    ceap = {}
    for caminho in sorted(glob.glob(str(DADOS / "ceap/2026/??.json"))):
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        for pid, dep in (d.get("deputados") or {}).items():
            ceap[str(pid)] = dep
    if base_dep:
        ctx["deputados_total"] = len(base_dep.get("deputados") or [])
        usados, soma_ex, n_ex = set(), 0.0, 0
        for d in base_dep.get("deputados") or []:
            s = slug_parlamentar(d["nome"], d["uf"], usados, d["id"])
            dep = ceap.get(str(d["id"]))
            if dep and dep.get("total") is not None:
                soma_ex += dep["total"]
                n_ex += 1
                lista.append({"nome": d["nome"], "casa": "Câmara dos Deputados",
                              "uf": d["uf"], "partido": d.get("partido"),
                              "cota": dep["total"], "notas": dep.get("totalNotas"),
                              "url": f"deputados/{s}/"})
        ctx["ceap_exercicio"], ctx["ceap_exercicio_total"] = n_ex, round(soma_ex, 2)
    base_sen = carregar("senado/senadores.json")
    if base_sen:
        senadores = base_sen.get("senadores") or []
        ctx["senadores_total"] = len(senadores)
        usados, soma, n = set(), 0.0, 0
        for s in senadores:
            sl = slug_parlamentar(s["nome"], s["uf"], usados, s["id"])
            if s.get("cotaGastaAno") is not None:
                soma += s["cotaGastaAno"]
                n += 1
                lista.append({"nome": s["nome"], "casa": "Senado Federal",
                              "uf": s["uf"], "partido": s.get("partido"),
                              "cota": s["cotaGastaAno"], "notas": None,
                              "url": f"senadores/{sl}/"})
        ctx["senadores_com_cota"], ctx["ceaps_total_declarado"] = n, round(soma, 2)
    return lista, ctx


def municipios():
    """Lista IBGE local: [{ibge, nome, uf, slug, populacao}] + resumo."""
    lista, resumo = [], carregar("municipios/lista/resumo.json")
    for caminho in sorted(glob.glob(str(DADOS / "municipios/lista/??.json"))):
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        for m in d.get("municipios") or []:
            pop = (m.get("populacao") or {}).get("valor")
            lista.append({"ibge": str(m["ibge"]), "nome": m["nome"],
                          "uf": m["uf"], "slug": m["slug"], "populacao": pop})
    return lista, resumo


# ── sobre / dúvidas ───────────────────────────────────────────────────────

def pagina_sobre():
    icp = carregar("icp.json")
    partes = ["<h1>Sobre e metodologia</h1>",
              "<p>O Cofre Aberto Brasil reúne, num só lugar, dados públicos de "
              "gasto e de mandato em âmbito nacional: a cota dos deputados "
              "federais e dos senadores, as emendas parlamentares, a "
              "Presidência, o Supremo Tribunal Federal, os municípios e os "
              "alertas de contratação. Mato Grosso do Sul é o estado-modelo, "
              "com profundidade própria no Cofre Aberto MS; a cobertura "
              "nacional avança base a base, sempre declarando o que já entrou "
              "e o que ainda falta.</p>",
              "<h2>Como contamos</h2>",
              "<p>Cada base vem da fonte oficial do próprio órgão, sem "
              "intermediário. A coleta grava os registros como publicados e a "
              "conferência compara a soma do que foi lido, registro a registro, "
              "com o total que a própria fonte declara, quando ela declara um. "
              "Divergência fica visível na página, sem tolerância e sem ajuste "
              "silencioso: centavo conta. Quando a fonte não informa, está "
              "inacessível ou não permite fechar a conferência, o item entra "
              "como <b>não verificado</b>, com o motivo ao lado — ausência de "
              "dado nunca vira zero. Duplicidade ou inconsistência originada "
              "na própria fonte é rotulada como <b>problema na fonte</b> e "
              "declarada como tal.</p>",
              "<p>Etapa do gasto é sempre separada: valor indicado não é "
              "empenhado, empenhado não é liquidado, liquidado não é pago, e "
              "valor de contrato não é valor pago. Emenda de bancada ou de "
              "comissão não é atribuída a um parlamentar individual. Alerta "
              "automático é <b>sinal de atenção</b> por regra objetiva aplicada "
              "igual para todos, com média, período e fonte ao lado — nunca "
              "acusação.</p>"]
    if icp:
        partes.append("<h2>Fontes e conferência, base a base</h2>")
        partes.append(
            f"<p>O Índice de Conferência Pública (ICP) mede, de 0 a 100, o "
            f"quanto cada base está conferida na fonte — não mede o órgão nem "
            f"o gasto. Metodologia {esc(icp.get('metodologia') or '')}. "
            f"Fórmula registrada na base: <code>{esc(icp.get('formula') or '')}</code>. "
            f"Nota geral: <b>não verificado</b> — {esc(icp.get('notaGeralMotivo') or 'sem nota geral nesta versão')}. "
            f"Detalhe completo em <a href=\"../icp/\">ICP por base</a>. "
            f"Índice gerado em {data_br(icp.get('geradoEm'))} "
            f"({esc(icp.get('fuso') or 'America/Campo_Grande')}).</p>")
        linhas = []
        for b in icp.get("bases") or []:
            fonte = b.get("fonte")
            if isinstance(fonte, dict):
                fonte = "; ".join(f"{k}: {v}" for k, v in fonte.items())
            nota = b.get("nota")
            linhas.append([esc(b.get("nome") or b.get("id")),
                           esc(b.get("orgao") or "—"),
                           f"{nota}/100" if nota is not None else "não verificado",
                           esc(b.get("statusRotulo") or "—"),
                           esc(fonte or "não verificado — fonte não registrada na base")])
        partes.append(tabela(["Base", "Órgão", "ICP", "Estado da conferência",
                              "Fonte oficial registrada"], linhas, valores=(2,)))
        partes.append("<h3>Limitações declaradas de cada base</h3>")
        for b in icp.get("bases") or []:
            lims = b.get("limitacoes") or []
            if lims:
                itens = "".join(f"<li>{esc(x)}</li>" for x in lims)
                partes.append(f"<p><b>{esc(b.get('nome') or b.get('id'))}</b></p>"
                              f"<ul class='lista'>{itens}</ul>")
    else:
        partes.append(aviso("<b>Não verificado:</b> o arquivo do ICP "
                            "(dados/icp.json) não está nesta base local; fontes e "
                            "notas por base ficam não verificadas até a próxima coleta."))
    partes += [
        "<h2>O que não fazemos</h2>",
        "<ul class='lista'>"
        "<li>Não publicamos CPF, nem nome de servidor ou de sócio sem aprovação "
        "expressa; pessoa física aparece só em agregado, sem nome.</li>"
        "<li>Não transformamos sinal de atenção em acusação, nem gasto alto em "
        "irregularidade: usar a cota é previsto, e o teto varia.</li>"
        "<li>Não somamos etapas diferentes do gasto nem cortes diferentes da "
        "mesma fonte como se fossem a mesma coisa.</li>"
        "<li>Não preenchemos lacuna com estimativa disfarçada de dado: o que a "
        "fonte não publica fica como não verificado, com o motivo.</li>"
        "<li>Não afrouxamos regra, fórmula ou teto do ICP para elevar nota de "
        "conferência; o peso de uma base mede a relevância do gasto, nunca a "
        "facilidade da conferência.</li>"
        "<li>Não comparamos verba de naturezas diferentes como se fossem "
        "equivalentes — por exemplo, cota estadual com cota federal.</li></ul>",
        "<h2>Correções</h2>",
        "<p>Erro nosso, quando encontrado, é corrigido e gera nota de correção "
        "com data na página afetada. Divergência que nasce na fonte oficial não "
        "é corrigida por conta própria: os dois números ficam visíveis até a "
        "fonte esclarecer. Encontrou um número que não fecha com a fonte "
        "oficial? Confira primeiro a data da coleta no rodapé da página — a "
        "fonte pode ter atualizado depois — e compare com o arquivo aberto em "
        "<a href=\"../dados/\">Dados abertos (CSV)</a>, que traz a mesma base "
        "em formato reutilizável.</p>",
        "<p>Os dados compilados são livres sob CC BY 4.0, citando o Cofre "
        "Aberto Brasil, a fonte oficial de cada dado e a data de acesso. "
        "Código, layout, textos, nome e organização das páginas têm todos os "
        "direitos reservados.</p>",
        "<p class='nota'>Veja também: <a href=\"../duvidas/\">Dúvidas "
        "frequentes</a> · <a href=\"../icp/\">ICP por base</a> · "
        "<a href=\"../explore/\">Explore além da cota</a></p>",
    ]
    return gravar("sobre", "Sobre e metodologia", "".join(partes),
                  rodape_padrao("fontes oficiais de cada base, registradas no ICP local"),
                  "sobre")


def pagina_duvidas(ctx):
    conf = carregar("ceap/2026/conferencia.json") or {}
    emendas = carregar("emendas/resumo.json") or {}
    etapas = (emendas.get("etapas") or {}).get("geral") or {}
    icp = carregar("icp.json") or {}
    notas_icp = "; ".join(
        f"{b.get('nome')}: {b.get('nota')}/100"
        for b in icp.get("bases") or [] if b.get("nota") is not None)
    # categorias reais das duas cotas, a partir das bases locais
    cats_dep = Counter()
    for caminho in sorted(glob.glob(str(DADOS / "ceap/2026/??.json"))):
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        for dep in (d.get("deputados") or {}).values():
            for c in dep.get("categorias") or []:
                cats_dep[(c.get("categoria") or "").strip().rstrip(".")] += c.get("valor") or 0
    sen = carregar("senado/senadores.json") or {}
    cats_sen = Counter()
    for s in sen.get("senadores") or []:
        for k, v in (s.get("ceaps") or {}).items():
            cats_sen[k] += v or 0
    lista_dep = ", ".join(k.lower() for k, _ in cats_dep.most_common()) or \
        "não verificado — categorias não estão na base local"
    lista_sen = ", ".join(k.lower() for k, _ in cats_sen.most_common()) or \
        "não verificado — categorias não estão na base local"
    qa = [
        ("O que é a cota parlamentar?",
         "É a verba mensal que cada deputado federal (CEAP, na Câmara) e cada "
         "senador (CEAPS, no Senado) pode usar para despesas do mandato, "
         "mediante apresentação de nota ou documento equivalente à Casa. Não é "
         "salário: é reembolso ou pagamento de despesa comprovada, dentro de "
         "categorias previstas e de um teto que varia — na Câmara, conforme o "
         "estado do deputado. Nesta base, a cota de 2026 soma "
         f"{brl(ctx.get('ceap_total'))} na Câmara ({num(ctx.get('ceap_notas'))} "
         f"notas lidas) e {brl(ctx.get('ceaps_total_declarado'))} declarados "
         "pela fonte no Senado. Gasto alto dentro da regra é sinal de atenção "
         "para olhar de perto, não irregularidade."),
        ("Quais categorias entram na cota?",
         f"Na Câmara, as categorias que aparecem nas notas coletadas de 2026 "
         f"são: {esc(lista_dep)}. No Senado, as categorias declaradas na base "
         f"são: {esc(lista_sen)}. Categoria com valor negativo é estorno ou "
         "compensação publicado pela própria fonte e entra na soma como "
         "publicado. O detalhe por parlamentar está na ficha de cada um."),
        ("Por que o número de hoje pode mudar amanhã? (defasagem)",
         "Porque a fonte publica com atraso e corrige depois: nota apresentada "
         "num mês pode ser paga e publicada no seguinte, e documento pode ser "
         "retificado pela Casa. Por isso cada página mostra a data da coleta e "
         "o período coberto, e parlamentar sem nota na coleta mais recente "
         "aparece como não verificado — a fonte não informa se é cota não "
         "usada, posse recente ou defasagem de apresentação. Ausência nunca "
         "vira zero."),
        ("Como confiro uma nota eu mesmo?",
         "Abra a ficha do parlamentar: as notas mais recentes trazem data, "
         "fornecedor, categoria, valor e, quando a Casa publica, o link "
         "oficial do documento. O arquivo notas.csv da ficha traz todas as "
         "notas lidas. Some as notas e compare com o total da ficha; no "
         "Senado, compare também com o total declarado pela fonte — se não "
         "fechar, a divergência fica visível na própria ficha, sem ajuste. "
         "Os arquivos abertos em Dados (CSV) permitem refazer as somas fora "
         "do site."),
        ("Emenda indicada, empenhada, liquidada e paga: qual é a diferença?",
         "São etapas do mesmo dinheiro, e nunca são somadas entre si. "
         "Indicado é o valor que o autor destinou; empenhado é a reserva "
         "formal no orçamento; liquidado é a etapa em que a entrega foi "
         "reconhecida; pago é o dinheiro que saiu. Nas emendas de 2026 "
         f"coletadas: empenhado {brl(etapas.get('empenhado'))}, liquidado "
         f"{brl(etapas.get('liquidado'))}, pago {brl(etapas.get('pago'))}. "
         "O valor indicado por emenda é <b>não verificado</b> nesta base: o "
         "arquivo em massa da CGU publica empenhado, liquidado, pago e "
         "restos, mas não a dotação indicada por emenda. Emenda de bancada "
         "ou de comissão não é atribuída a um parlamentar individual."),
        ("Quem recebeu o dinheiro das emendas?",
         "A página de <a href=\"../favorecidos/\">favorecidos</a> mostra quem "
         "recebeu pagamentos de emendas no ano, só com CNPJ publicado. É um "
         "corte diferente do pago das emendas do ano: inclui emendas de anos "
         "anteriores pagas neste ano, então os dois totais não se somam. "
         "Pessoa física entra só em agregado, sem nome."),
        ("O que é o ICP e por que a nota não é 100?",
         "O Índice de Conferência Pública mede o quanto cada base está "
         "conferida na fonte oficial, de 0 a 100 — não mede o órgão nem a "
         "qualidade do gasto. Nota baixa costuma significar conferência "
         "ainda parcial, cobertura incompleta ou divergência aberta na "
         f"fonte. Notas atuais por base: {esc(notas_icp) if notas_icp else 'não verificado — ICP fora da base local'}. "
         "Nenhuma regra é afrouxada para a nota subir; o detalhe está em "
         "<a href=\"../icp/\">ICP por base</a>."),
        ("O que significa “não verificado” e “sinal de atenção”?",
         "Não verificado quer dizer que a fonte não informa, está inacessível "
         "ou não permite fechar a conferência — o motivo vai ao lado, e o "
         "item não entra como zero. Sinal de atenção é um alerta por regra "
         "objetiva, aplicada igual para todos, com média, período e fonte ao "
         "lado: serve para olhar de perto, nunca é acusação."),
        ("Posso reutilizar os dados?",
         "Sim. Os dados compilados são livres sob CC BY 4.0, citando o Cofre "
         "Aberto Brasil, a fonte oficial de cada dado e a data de acesso. "
         "Código, layout e textos têm todos os direitos reservados."),
    ]
    corpo = ("<h1>Dúvidas frequentes</h1>"
             "<p>Respostas curtas, com os números da base coletada ao lado. "
             "O método completo está em <a href=\"../sobre/\">Sobre e "
             "metodologia</a>.</p>"
             + "".join(f"<details><summary>{esc(p)}</summary><p>{r}</p></details>"
                       for p, r in qa))
    return gravar("duvidas", "Dúvidas frequentes", corpo,
                  rodape_padrao("Câmara dos Deputados, Senado Federal e CGU, "
                                "conforme a base de cada resposta"), "duvidas")


# ── salários / escala / roleta ────────────────────────────────────────────

def pagina_salarios():
    stf = carregar("stf/stf.json")
    pres = carregar("presidencia/presidencia.json")
    partes = ["<h1>Salários e subsídios</h1>",
              "<p>Quanto ganham, pelo que as bases locais publicam, as "
              "autoridades federais — separado da cota, que é verba de "
              "mandato e não salário. Nome de servidor não é publicado nesta "
              "página; ministro e autoridade entram em agregado.</p>"]
    subsidio = (stf or {}).get("subsidio")
    serie_pres = (pres or {}).get("subsidio") or []
    if subsidio:
        desde = ""
        for item in serie_pres:
            if item.get("valor") == subsidio:
                desde = f" desde {data_br(item.get('desde'))}"
        partes.append(cartoes([
            (brl(subsidio), f"subsídio de referência registrado na base do STF{desde}; "
                             "é também o valor do teto de referência usado nas bases locais"),
            (brl(subsidio * 12), "o mesmo subsídio em 12 meses, sem 13º nem adicionais"),
        ]))
        partes.append(
            "<p>Deputado federal e senador recebem subsídio parlamentar no "
            "mesmo patamar de referência registrado acima. O contracheque "
            "individual de cada parlamentar é <b>não verificado</b> nesta "
            "base: a coleta local guarda a cota (CEAP/CEAPS), não a folha de "
            "pagamento das Casas. Auxílios, verbas indenizatórias e demais "
            "parcelas fora do subsídio também ficam não verificados aqui, "
            "porque não estão nas bases locais coletadas.</p>")
    else:
        partes.append(aviso("<b>Não verificado:</b> o subsídio de referência "
                            "não está na base local do STF nesta coleta."))
    if serie_pres:
        linhas = [[data_br(i.get("desde")), brl(i.get("valor"))]
                  for i in serie_pres]
        partes.append("<h2>Subsídio da Presidência na série coletada</h2>"
                      "<p>Valores registrados na base da Presidência, por "
                      "data de início de vigência na fonte.</p>"
                      + tabela(["Desde", "Subsídio mensal"], linhas, valores=(1,)))
    if stf:
        rem = stf.get("remuneracao") or {}
        ultimo = rem.get("ultimoMes") or {}
        ministros = ultimo.get("ministros") or []
        if ministros:
            def mediana(campo):
                vals = [m[campo] for m in ministros if m.get(campo) is not None]
                return statistics.median(vals) if vals else None
            liquidos = [m["liquido"] for m in ministros if m.get("liquido") is not None]
            partes.append(
                f"<h2>STF: contracheques em agregado</h2>"
                f"<p>Último mês publicado na base: {mes_br(ultimo.get('mes'))}, "
                f"com {len(ministros)} ministros no recorte (período coletado "
                f"de {mes_br(rem.get('de'))} a {mes_br(rem.get('ate'))}). "
                "Valores em mediana do grupo, sem nome: a ficha completa está "
                "em <a href=\"../stf/\">STF</a>.</p>"
                + cartoes([
                    (brl(mediana("base")), "mediana da remuneração base no mês"),
                    (brl(mediana("outras")), "mediana de outras verbas no mês"),
                    (brl(mediana("descontos")), "mediana dos descontos no mês"),
                    (brl(mediana("liquido")),
                     f"mediana do líquido (menor {brl(min(liquidos))}, maior "
                     f"{brl(max(liquidos))})" if liquidos else "mediana do líquido"),
                ]))
        pessoal = (stf.get("pessoal") or {}).get("serie") or []
        if pessoal:
            u = pessoal[-1]
            partes.append(
                f"<p>Despesa com pessoal do STF no último quadrimestre "
                f"coletado ({esc(u.get('periodo'))}): bruta {brl(u.get('bruta'))}, "
                f"ativos {brl(u.get('ativos'))}, inativos {brl(u.get('inativos'))} "
                "(SICONFI/Tesouro Nacional, Relatório de Gestão Fiscal).</p>")
        partes.append(aviso(
            "<b>Não verificado:</b> diárias, passagens e contratos do STF — o "
            "portal de transparência do tribunal recusa acessos de fora do "
            "Brasil nesta coleta; contracheques após "
            f"{mes_br(rem.get('ate'))} aguardam a fonte publicar (atraso da "
            "fonte, não zero)."))
    if pres:
        rem = pres.get("remuneracao") or {}
        ministros = rem.get("ministros") or []
        if ministros:
            def med(campo):
                vals = [m[campo] for m in ministros if m.get(campo) is not None]
                return statistics.median(vals) if vals else None
            com_abate = [m for m in ministros if (m.get("abateTeto") or 0) < 0]
            partes.append(
                f"<h2>Ministros em agregado</h2><p>Remuneração de "
                f"{len(ministros)} ministros no mês {esc(rem.get('mes'))} da "
                "base da Presidência, em mediana e sem nome nesta página. "
                f"{len(com_abate)} tiveram abate-teto no mês, somando "
                f"{brl(abs(sum(m.get('abateTeto') or 0 for m in com_abate)))} "
                "de corte pelo teto.</p>"
                + cartoes([
                    (brl(med("bruto")), "mediana do bruto no mês"),
                    (brl(med("liquido")), "mediana do líquido no mês"),
                    (brl(med("eventuais")), "mediana de verbas eventuais no mês"),
                ]))
    partes.append(aviso(
        "<b>Não verificado:</b> equivalência com o salário mínimo. O valor "
        "vigente e o ato que o fixa não estão nas bases locais coletadas, e "
        "esta página não publica equivalência sem valor e fonte registrados "
        "na base. Assim que a referência entrar na coleta, a conta aparece "
        "aqui com a fonte ao lado."))
    fonte = "STF (contracheques via DadosJusBr; pessoal via SICONFI/Tesouro) e Presidência (CGU)"
    return gravar("salarios", "Salários e subsídios", "".join(partes),
                  rodape_padrao(fonte), "salarios")


def pagina_quanto(ctx, lista_mun, resumo_mun):
    total = ctx.get("ceap_total")
    partes = ["<h1>Quanto custa, em escala</h1>",
              "<p>Um total grande, sozinho, diz pouco. Aqui o gasto da cota "
              "dos deputados federais em 2026 é convertido só em equivalências "
              "internas, calculadas das próprias bases coletadas — sem preço "
              "de cesta, ambulância ou qualquer referência externa que não "
              "esteja registrada na base com fonte.</p>"]
    if not total:
        partes.append(aviso("<b>Não verificado:</b> o total da CEAP de 2026 "
                            "não está na conferência local nesta coleta."))
        return gravar("quanto", "Quanto custa, em escala", "".join(partes),
                      rodape_padrao("Câmara dos Deputados (CEAP)"), "quanto")
    pop = sum(m["populacao"] or 0 for m in lista_mun)
    coleta = ctx.get("ceap_coleta")
    dias = None
    if coleta:
        try:
            d = date.fromisoformat(str(coleta)[:10])
            dias = (d - date(d.year, 1, 1)).days + 1
        except ValueError:
            dias = None
    stf = carregar("stf/stf.json") or {}
    subsidio = stf.get("subsidio")
    cartoes_itens = [
        (brl(total), f"CEAP 2026 somada das {num(ctx.get('ceap_notas'))} notas "
                      f"lidas, de {num(ctx.get('ceap_com_nota'))} deputados com "
                      "nota (inclui suplentes com nota na fonte)"),
    ]
    if pop:
        cartoes_itens.append(
            (brl(total / pop),
             f"por habitante, dividindo pela população estimada somada dos "
             f"{num(len(lista_mun))} municípios da lista do IBGE "
             f"({num(pop)} pessoas; Brasília/DF não é município e fica fora "
             "da soma, como declarado na base)"))
    if dias:
        cartoes_itens.append(
            (brl(total / dias),
             f"por dia do período coletado (1º de janeiro até a coleta de "
             f"{data_br(coleta)}, {num(dias)} dias; nota apresentada com "
             "atraso entra quando a fonte publica)"))
    if ctx.get("ceap_exercicio"):
        cartoes_itens.append(
            (brl(ctx["ceap_exercicio_total"] / ctx["ceap_exercicio"]),
             f"média por deputado em exercício com cota coletada "
             f"({num(ctx['ceap_exercicio'])} de {num(ctx.get('deputados_total'))}; "
             "quem não tem nota na fonte fica não verificado, fora da média)"))
    if ctx.get("ceap_notas"):
        cartoes_itens.append(
            (brl(total / ctx["ceap_notas"]), "valor médio de cada nota lida"))
    if subsidio:
        cartoes_itens.append(
            (f"{num(round(total / subsidio))} meses",
             f"de subsídio de referência ({brl(subsidio)}, registrado na base "
             f"do STF) — cerca de {total / subsidio / 12:.0f} anos de um "
             "subsídio mensal"))
    if ctx.get("ceaps_total_declarado"):
        cartoes_itens.append(
            (f"{total / ctx['ceaps_total_declarado']:.1f}×".replace(".", ","),
             f"a CEAPS declarada dos senadores no mesmo ano "
             f"({brl(ctx['ceaps_total_declarado'])}, "
             f"{num(ctx.get('senadores_com_cota'))} senadores com cota; casas "
             "de tamanhos diferentes, comparação só de escala)"))
    partes.append(cartoes(cartoes_itens))
    partes.append(
        "<h2>Como ler esta escala</h2><p>Equivalência interna não é juízo de "
        "valor: ela só traduz um total para unidades que já estão na base "
        "(habitante da lista do IBGE, dia do período coletado, deputado com "
        "cota, nota lida, subsídio de referência). O teto da cota varia por "
        "estado, usar a cota é previsto e gasto alto é sinal de atenção para "
        "olhar a ficha — não irregularidade. Referências externas de preço "
        "(cesta básica, veículo, obra) ficam <b>não verificadas</b> nesta "
        "página enquanto não houver valor e fonte registrados na coleta "
        "local.</p>"
        "<p class='nota'>Veja a ficha de cada deputado em "
        "<a href=\"../deputados/\">Deputados federais</a> e a média da Casa "
        "no <a href=\"../ranking/\">Ranking</a>.</p>")
    return gravar("quanto", "Quanto custa, em escala", "".join(partes),
                  rodape_padrao("Câmara dos Deputados (CEAP 2026), IBGE "
                                "(população estimada dos municípios) e STF "
                                "(subsídio de referência)"), "quanto")


def pagina_roleta(parlamentares):
    dados_js = json.dumps(
        [{"nome": p["nome"], "casa": p["casa"], "uf": p["uf"],
          "partido": p["partido"] or "", "cota": p["cota"],
          "url": "../" + p["url"]} for p in parlamentares],
        ensure_ascii=False)
    corpo = (
        "<h1>Roleta de parlamentares</h1>"
        "<p>Um sorteio sem curadoria: cada clique escolhe, com a mesma "
        f"chance, um dos {num(len(parlamentares))} parlamentares com cota "
        "coletada em 2026 (deputados federais em exercício com nota na CEAP "
        "e senadores com cota declarada na CEAPS). Quem está sem cota na "
        "fonte fica fora do sorteio e aparece como não verificado na lista "
        "da Casa. O sorteio roda no seu navegador; nada é enviado.</p>"
        "<p><button class='acao' id='sortear' type='button'>Sortear um "
        "parlamentar</button></p>"
        "<div class='resultado' id='resultado' aria-live='polite'>"
        "<p class='nota'>Nenhum sorteio ainda nesta visita.</p></div>"
        "<p class='nota'>Cota é verba de mandato com nota apresentada, não "
        "salário. O valor sorteado é o total coletado de 2026 até a última "
        "coleta; o detalhe, nota a nota, está na ficha.</p>"
        "<script>var PARLAMENTARES=" + dados_js + ";"
        "function brl(v){return v.toLocaleString('pt-BR',{style:'currency',currency:'BRL'});}"
        "document.getElementById('sortear').addEventListener('click',function(){"
        "var p=PARLAMENTARES[Math.floor(Math.random()*PARLAMENTARES.length)];"
        "var r=document.getElementById('resultado');r.textContent='';"
        "var cartao=document.createElement('div');cartao.className='cartao';"
        "var titulo=document.createElement('div');titulo.className='titulo';"
        "titulo.textContent=p.nome;cartao.appendChild(titulo);"
        "var meta=document.createElement('div');meta.className='rot';"
        "meta.textContent=p.casa+' · '+p.uf+(p.partido?' · '+p.partido:'');"
        "cartao.appendChild(meta);"
        "var num=document.createElement('div');num.className='num';"
        "num.textContent=brl(p.cota);cartao.appendChild(num);"
        "var rot=document.createElement('div');rot.className='rot';"
        "rot.textContent='cota coletada em 2026';cartao.appendChild(rot);"
        "var link=document.createElement('a');link.href=p.url;"
        "link.textContent='Abrir a ficha completa';cartao.appendChild(link);"
        "r.appendChild(cartao);});</script>")
    return gravar("roleta", "Roleta de parlamentares", corpo,
                  rodape_padrao("Câmara dos Deputados (CEAP) e Senado Federal (CEAPS)"),
                  "roleta")


# ── estaduais / executivo / viagens ───────────────────────────────────────

NOMES_UF = {
    "AC": "Acre", "AL": "Alagoas", "AM": "Amazonas", "AP": "Amapá",
    "BA": "Bahia", "CE": "Ceará", "DF": "Distrito Federal",
    "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão",
    "MG": "Minas Gerais", "MS": "Mato Grosso do Sul", "MT": "Mato Grosso",
    "PA": "Pará", "PB": "Paraíba", "PE": "Pernambuco", "PI": "Piauí",
    "PR": "Paraná", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte",
    "RO": "Rondônia", "RR": "Roraima", "RS": "Rio Grande do Sul",
    "SC": "Santa Catarina", "SE": "Sergipe", "SP": "São Paulo",
    "TO": "Tocantins",
}


def pagina_estaduais():
    linhas = []
    for uf in UFS:
        casa = "Câmara Legislativa" if uf == "DF" else "Assembleia Legislativa"
        if uf == "MS":
            estado = ("profundidade no <a href=\"https://cofreabertoms.com.br\" "
                      "target=\"_blank\" rel=\"noopener\">Cofre Aberto MS ↗</a> "
                      "(estado-modelo); painel federal da UF em "
                      "<a href=\"../uf/ms/\">uf/ms</a>")
        else:
            estado = ("<b>não verificado</b> — assembleia ainda sem coleta "
                      "nesta base; a cobertura nacional avança estado a "
                      "estado e a ausência não é zero gasto")
        linhas.append([f"{uf} — {esc(NOMES_UF[uf])}", casa, estado])
    corpo = (
        "<h1>Assembleias estaduais: cobertura declarada</h1>"
        "<p>Esta página declara o estado real da cobertura estadual, sem "
        "preencher lacuna. Só Mato Grosso do Sul, o estado-modelo, tem "
        "profundidade hoje, no projeto irmão Cofre Aberto MS. As demais "
        "assembleias — e a Câmara Legislativa do Distrito Federal — ainda "
        "não foram coletadas nesta base: entram como <b>não verificado</b>, "
        "com o motivo, até a coleta de cada estado entrar e passar pela "
        "mesma conferência das bases federais.</p>"
        "<p>Verba estadual e cota federal têm naturezas, tetos e regras "
        "diferentes em cada Casa; por isso esta página não compara valores "
        "entre assembleias e Congresso, nem monta ranking estadual com dado "
        "parcial. Quando um estado entrar, a página dele nasce com fonte, "
        "período, data da coleta e nota de conferência próprios.</p>"
        + tabela(["UF", "Casa", "Cobertura nesta base"], linhas)
        + "<p class='nota'>O painel federal de cada UF (deputados e "
          "senadores do estado) está em <a href=\"../index.html#estados\">"
          "Os 27 estados</a>; os municípios, em "
          "<a href=\"../municipios/\">Municípios</a>.</p>")
    return gravar("estaduais", "Assembleias estaduais", corpo,
                  rodape_padrao("cobertura declarada do projeto; profundidade "
                                "de MS no Cofre Aberto MS"), "estaduais")


def pagina_executivo():
    pres = carregar("presidencia/presidencia.json")
    resumo = carregar("presidencia/resumo.json") or {}
    partes = ["<h1>Executivo: cartão corporativo da Presidência</h1>",
              "<p>O cartão de pagamento do governo federal no âmbito da "
              "Presidência da República, mês a mês, a partir dos dados "
              "abertos da CGU já coletados. A maior parte do valor é "
              "classificada como sigilosa na fonte: o total é público, o "
              "detalhe de quem recebeu essa parte é <b>não verificado</b>.</p>"]
    if not pres:
        partes.append(aviso("<b>Não verificado:</b> a base da Presidência "
                            "não está nesta coleta local."))
        return gravar("executivo", "Executivo", "".join(partes),
                      rodape_padrao("Portal da Transparência (CGU)"), "executivo")
    cartao = pres.get("cartao") or {}
    serie = cartao.get("serie") or []
    por_presidente = cartao.get("porPresidente") or []
    total_geral = sum(p.get("total") or 0 for p in por_presidente)
    sigiloso_geral = sum(p.get("sigiloso") or 0 for p in por_presidente)
    if serie:
        partes.append(cartoes([
            (brl(total_geral),
             f"total do cartão da Presidência de {mes_br(serie[0].get('mes'))} "
             f"a {mes_br(serie[-1].get('mes'))} ({num(len(serie))} meses)"),
            (pct(sigiloso_geral, total_geral),
             f"do total é sigiloso na fonte ({brl(sigiloso_geral)}); o "
             "favorecido dessa parte é não verificado"),
            (brl(total_geral / len(serie)) if serie else "não verificado",
             "média mensal do período inteiro coletado"),
        ]))
    for div in resumo.get("divergenciasConhecidas") or []:
        partes.append(aviso(
            f"<b>Problema na fonte ({esc(div.get('mes') or '')}):</b> "
            f"{esc(div.get('descricao') or '')}. O mês entra nos totais como "
            "publicado, sem ajuste, e fica sinalizado aqui como sinal de "
            "atenção até a fonte esclarecer."))
    if por_presidente:
        linhas = []
        for p in por_presidente:
            linhas.append([
                esc(p.get("presidente")), f"{mes_br(p.get('de'))} a {mes_br(p.get('ate'))}",
                num(p.get("meses")), brl(p.get("total")),
                pct(p.get("sigiloso") or 0, p.get("total") or 0),
                brl(p.get("mediaMensal")), brl(p.get("vice"))])
        partes.append("<h2>Por mandato</h2>"
                      "<p>Recorte como publicado na fonte, por presidente em "
                      "exercício no mês. Mandatos têm durações diferentes; a "
                      "média mensal vai ao lado para a comparação não enganar. "
                      "A coluna da Vice-Presidência é o cartão da "
                      "Vice-Presidência no mesmo período, separado do total "
                      "da Presidência.</p>"
                      + tabela(["Presidente", "Período", "Meses", "Total",
                                "Sigiloso", "Média mensal", "Vice-Presidência"],
                               linhas, valores=(2, 3, 4, 5, 6)))
        linhas_un = []
        for p in por_presidente:
            for u in p.get("unidades") or []:
                linhas_un.append([esc(p.get("presidente")),
                                  esc(u.get("unidade")), brl(u.get("valor")),
                                  pct(u.get("valor") or 0, p.get("total") or 0)])
        if linhas_un:
            partes.append("<h2>Por órgão/unidade, em agregado</h2>"
                          "<p>Unidades gestoras como agregadas na base "
                          "coletada, sem nome de servidor. O detalhamento "
                          "por servidor é <b>não verificado</b> nesta "
                          "página: a base local não traz esse recorte em "
                          "agregado sem nome, e nome de servidor não é "
                          "publicado sem aprovação expressa.</p>"
                          + tabela(["Mandato", "Unidade", "Valor", "Do total do mandato"],
                                   linhas_un, valores=(2, 3)))
    if serie:
        ultimos = serie[-24:]
        linhas = [[mes_br(s.get("mes")), esc(s.get("presidente")),
                   brl(s.get("pr")), brl(s.get("prSig")),
                   pct(s.get("prSig") or 0, s.get("pr") or 0),
                   brl(s.get("vice"))] for s in reversed(ultimos)]
        partes.append("<h2>Série mensal (últimos 24 meses coletados)</h2>"
                      + tabela(["Mês", "Presidente", "Presidência", "Sigiloso",
                                "% sigiloso", "Vice-Presidência"],
                               linhas, valores=(2, 3, 4, 5)))
        por_ano = defaultdict(lambda: [0.0, 0.0, 0])
        for s in serie:
            ano = str(s.get("mes") or "")[:4]
            por_ano[ano][0] += s.get("pr") or 0
            por_ano[ano][1] += s.get("prSig") or 0
            por_ano[ano][2] += 1
        linhas_ano = [[ano, num(v[2]), brl(v[0]), pct(v[1], v[0])]
                      for ano, v in sorted(por_ano.items())]
        partes.append("<h2>Série anual completa</h2>"
                      "<p>Ano com menos de 12 meses é ano parcial da série "
                      "(início, fim ou coleta ainda em curso), declarado na "
                      "coluna de meses.</p>"
                      + tabela(["Ano", "Meses na série", "Total", "% sigiloso"],
                               linhas_ano, valores=(1, 2, 3)))
    orcamento = pres.get("orcamento") or []
    if orcamento:
        linhas = [[str(o.get("ano")), brl(o.get("empenhado")),
                   brl(o.get("realizado"))] for o in orcamento]
        partes.append("<h2>Contexto: orçamento da Presidência</h2>"
                      "<p>Empenhado e realizado são etapas diferentes e não "
                      "se somam; o cartão acima é uma fração pequena deste "
                      "orçamento. Detalhe em <a href=\"../presidencia/\">"
                      "Presidência</a>.</p>"
                      + tabela(["Ano", "Empenhado", "Realizado"], linhas,
                               valores=(1, 2)))
    partes.append(aviso(
        "<b>Não verificado:</b> quem recebeu a parte sigilosa do cartão (a "
        "fonte publica só o agregado); o cartão dos demais órgãos do "
        "Executivo fora do âmbito da Presidência, que ainda não entrou "
        "nesta base; e a conferência independente registro a registro na "
        "fonte, ainda não feita nesta base — as somas internas conferem, "
        "sem divergência interna, e a nota da base está no "
        "<a href=\"../icp/\">ICP</a>."))
    return gravar("executivo", "Executivo: cartão da Presidência",
                  "".join(partes),
                  rodape_padrao(pres.get("fonte") or "Portal da Transparência (CGU)"),
                  "executivo")


def pagina_viagens_gov():
    pres = carregar("presidencia/presidencia.json")
    partes = ["<h1>Viagens do governo</h1>",
              "<p>Viagens a serviço no âmbito da Presidência da República, "
              "ano a ano, dos dados abertos já coletados: diárias, passagens "
              "e outros custos separados, destinos mais frequentes e o "
              "recorte de ministros em agregado, sem nome nesta página.</p>"]
    if not pres or not pres.get("viagens"):
        partes.append(aviso("<b>Não verificado:</b> a base de viagens da "
                            "Presidência não está nesta coleta local."))
        return gravar("viagens-gov", "Viagens do governo", "".join(partes),
                      rodape_padrao("Portal da Transparência (CGU)"), "viagens-gov")
    viagens = pres["viagens"]
    anos = sorted(viagens)
    linhas, total_geral, viagens_geral = [], 0.0, 0
    for ano in anos:
        v = viagens[ano]
        p = v.get("presidencia") or {}
        total = (p.get("diarias") or 0) + (p.get("passagens") or 0) + (p.get("outros") or 0)
        total_geral += total
        viagens_geral += p.get("viagens") or 0
        linhas.append([ano, num(p.get("viagens")), num(v.get("pessoasPresidencia")),
                       brl(p.get("diarias")), brl(p.get("passagens")),
                       brl(p.get("outros")), brl(total)])
    partes.append(cartoes([
        (num(viagens_geral), f"viagens da Presidência de {anos[0]} a {anos[-1]}"),
        (brl(total_geral), "diárias + passagens + outros no mesmo período "
                            "(etapas do mesmo custo de viagem, somadas aqui "
                            "só como total da viagem)"),
        (brl(total_geral / viagens_geral) if viagens_geral else "não verificado",
         "custo médio por viagem no período"),
    ]))
    partes.append("<h2>Por ano</h2>"
                  "<p>“Outros” pode vir negativo na fonte (estorno ou "
                  "compensação) e entra como publicado. O ano mais recente "
                  "é parcial até a coleta fechar o ano.</p>"
                  + tabela(["Ano", "Viagens", "Pessoas", "Diárias",
                            "Passagens", "Outros", "Total"], linhas,
                           valores=(1, 2, 3, 4, 5, 6)))
    ultimo = anos[-1]
    destinos = viagens[ultimo].get("destinos") or []
    if destinos:
        linhas_d = [[esc(d.get("destino")), num(d.get("viagens"))]
                    for d in destinos]
        partes.append(f"<h2>Destinos mais frequentes em {esc(ultimo)}</h2>"
                      "<p>Contagem de viagens por destino como agregada na "
                      "base coletada. Destino sob sigilo, quando a fonte o "
                      "classifica assim, não é detalhado.</p>"
                      + tabela(["Destino", "Viagens"], linhas_d, valores=(1,)))
    linhas_m = []
    for ano in anos:
        ministros = viagens[ano].get("ministros") or []
        if ministros:
            linhas_m.append([
                ano, num(len(ministros)),
                num(sum(m.get("viagens") or 0 for m in ministros)),
                num(len({m.get("orgao") for m in ministros if m.get("orgao")})),
                brl(sum(m.get("total") or 0 for m in ministros))])
    if linhas_m:
        partes.append("<h2>Ministros, em agregado</h2>"
                      "<p>Recorte separado das viagens de ministros "
                      "registradas na base, somado sem nome nesta página. "
                      "Não some com a tabela da Presidência acima: são "
                      "recortes diferentes da mesma fonte e podem se "
                      "sobrepor.</p>"
                      + tabela(["Ano", "Ministros no recorte", "Viagens",
                                "Órgãos", "Total"], linhas_m,
                               valores=(1, 2, 3, 4)))
    partes.append(aviso(
        "<b>Não verificado:</b> viagens dos demais órgãos do Executivo fora "
        "dos recortes acima, que ainda não entraram nesta base; nome de "
        "viajante servidor, que não é publicado sem aprovação expressa "
        "(viagens entram em agregado); e o motivo de cada viagem, que a "
        "base coletada não traz em recorte publicável. Custo de viagem alto "
        "é sinal de atenção para olhar o destino e o período, não "
        "irregularidade."))
    return gravar("viagens-gov", "Viagens do governo", "".join(partes),
                  rodape_padrao(pres.get("fonte") or "Portal da Transparência (CGU)"),
                  "viagens-gov")


# ── favorecidos / cidades ─────────────────────────────────────────────────

def _cnpj_digitos(valor):
    return re.sub(r"\D", "", valor or "")


def _cnpj_formatado(digitos):
    if len(digitos) != 14:
        return digitos
    return (f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/"
            f"{digitos[8:12]}-{digitos[12:]}")


def _favorecidos_pj(base):
    """Só pessoa jurídica com CNPJ de 14 dígitos, na ordem da base (desc)."""
    return [f for f in base.get("favorecidos") or []
            if f.get("tipoFavorecidoFonte") == "Pessoa Jurídica"
            and len(_cnpj_digitos(f.get("cnpj"))) == 14]


def pagina_favorecidos():
    base = carregar("emendas/2026/favorecidos.json")
    if not base:
        corpo = ("<h1>Favorecidos de emendas</h1>" + aviso(
            "<b>Não verificado:</b> a base de favorecidos de emendas não "
            "está nesta coleta local."))
        return gravar("favorecidos", "Favorecidos de emendas", corpo,
                      rodape_padrao("Portal da Transparência (CGU)"), "favorecidos"), []
    pj = _favorecidos_pj(base)
    top100, top200 = pj[:100], pj[:200]
    total = base.get("totalRecebidoNoAno")
    # agregados fora do ranking: PF e registros sem CNPJ publicável
    grupos = defaultdict(lambda: [0.0, 0, 0])
    ids_pj = {id(f) for f in pj}
    for f in base.get("favorecidos") or []:
        if id(f) in ids_pj:
            continue
        rotulo = {
            "Pessoa Fisica": "Pessoas físicas (agregado, sem nome)",
            "Sem informação": "Sem informação na fonte",
            "Inscrição Genéric": "Inscrição genérica na fonte",
            "Unidade Gestora": "Unidade gestora sem CNPJ publicado",
        }.get(f.get("tipoFavorecidoFonte"),
              "Pessoa jurídica sem CNPJ publicado")
        g = grupos[rotulo]
        g[0] += f.get("valorRecebidoNoAno") or 0
        g[1] += f.get("pagamentos") or 0
        g[2] += 1
    linhas_grupo = [[esc(k), num(v[2]), num(v[1]), brl(v[0])]
                    for k, v in sorted(grupos.items(), key=lambda kv: -kv[1][0])]
    opcoes_uf = "".join(f'<option value="{uf}">{uf}</option>' for uf in UFS)
    linhas = []
    for i, f in enumerate(top100, 1):
        digitos = _cnpj_digitos(f.get("cnpj"))
        linhas.append(
            f'<tr data-uf="{esc(f.get("uf") or "")}"><td class="valor">{i}</td>'
            f'<td><a href="../favorecido/{digitos}/">'
            f'{esc(nome_publico(f.get("nome")))}</a>'
            f'<div class="meta">{esc(_cnpj_formatado(digitos))} · '
            f'{esc(f.get("naturezaJuridica") or "natureza não informada")}</div></td>'
            f'<td>{esc(f.get("municipio") or "não informado")}/'
            f'{esc(f.get("uf") or "—")}</td>'
            f'<td class="valor">{num(f.get("pagamentos"))}</td>'
            f'<td class="valor">{brl(f.get("valorRecebidoNoAno"))}</td>'
            f'<td class="valor">{pct(f.get("valorRecebidoNoAno") or 0, total or 0, 2)}</td></tr>')
    corpo = (
        "<h1>Favorecidos de emendas</h1>"
        f"<p>Quem recebeu pagamentos de emendas parlamentares em "
        f"{esc(base.get('ano'))}, no corte da fonte: {esc(base.get('corte') or '')} "
        "O ranking abaixo traz só pessoa jurídica com CNPJ publicado; "
        "pessoa física entra em agregado, sem nome, e registro sem CNPJ "
        "publicável fica fora do ranking, declarado em seguida.</p>"
        + cartoes([
            (brl(total), f"pagamentos de emendas feitos no ano "
                          f"({num(base.get('pagamentos'))} pagamentos)"),
            (num(base.get("favorecidosDistintos")),
             "favorecidos distintos na fonte"),
            (num(base.get("autoresDistintos")),
             "autores distintos ligados aos pagamentos (individuais e coletivos)"),
        ])
        + "<div class='busca-linha'><label class='meta' for='filtro-uf'>"
          "Filtrar o ranking por UF do favorecido</label>"
          "<select id='filtro-uf'><option value=''>Todas as UFs</option>"
          + opcoes_uf + "</select></div>"
        + "<p class='nota' id='filtro-nota'>Mostrando os 100 maiores "
          "favorecidos com CNPJ. O filtro recorta só estes 100; favorecido "
          "de uma UF fora do top 100 nacional não aparece aqui.</p>"
        + '<div class="rolagem"><table id="ranking-favorecidos"><thead><tr>'
          '<th class="valor">#</th><th>Favorecido (CNPJ)</th><th>Sede</th>'
          '<th class="valor">Pagamentos</th><th class="valor">Recebido no ano</th>'
          '<th class="valor">Do total</th></tr></thead><tbody>'
        + "".join(linhas) + "</tbody></table></div>"
        + "<h2>Fora do ranking, em agregado</h2>"
          "<p>Estes valores fazem parte do total acima, mas não entram no "
          "ranking por não terem CNPJ publicável nesta base ou por serem "
          "pessoa física. Nome de pessoa física e de sócio não é publicado.</p>"
        + tabela(["Grupo", "Registros", "Pagamentos", "Recebido no ano"],
                 linhas_grupo, valores=(1, 2, 3))
        + aviso("<b>Como ler:</b> recebido no ano não é o pago das emendas "
                "do ano — inclui emenda de ano anterior paga neste ano, e os "
                "dois cortes não se somam. Sede do favorecido não é o destino "
                "final do gasto. Valor alto é sinal de atenção para abrir a "
                "ficha e ver os autores, não irregularidade.")
        + "<script>var sel=document.getElementById('filtro-uf');"
          "sel.addEventListener('change',function(){var uf=sel.value;"
          "var linhas=document.querySelectorAll('#ranking-favorecidos tbody tr');"
          "var visiveis=0;linhas.forEach(function(tr){"
          "var mostra=!uf||tr.getAttribute('data-uf')===uf;"
          "tr.style.display=mostra?'':'none';if(mostra)visiveis++;});"
          "document.getElementById('filtro-nota').textContent=uf?"
          "('Mostrando '+visiveis+' dos 100 maiores favorecidos com CNPJ "
          "sediados em '+uf+'. O filtro recorta só o top 100 nacional.'):"
          "'Mostrando os 100 maiores favorecidos com CNPJ. O filtro recorta "
          "só estes 100.';});</script>")
    pagina_gerada = gravar(
        "favorecidos", "Favorecidos de emendas", corpo,
        rodape_padrao(f"{base.get('fonte') or 'Portal da Transparência (CGU)'}; "
                      f"coleta de {data_br(base.get('coletadoEm'))}"),
        "favorecidos")
    return pagina_gerada, top200


def paginas_favorecido(top200, base_total, fonte, coletado):
    geradas = []
    for f in top200:
        digitos = _cnpj_digitos(f.get("cnpj"))
        autores = sorted(f.get("autores") or [],
                         key=lambda a: -(a.get("valor") or 0))
        linhas = []
        for a in autores:
            tipo = "coletivo (bancada/comissão)" if a.get("coletivo") else "individual"
            linhas.append([esc(a.get("nome")), tipo, num(a.get("pagamentos")),
                           brl(a.get("valor"))])
        soma_autores = sum(a.get("valor") or 0 for a in autores)
        recebido = f.get("valorRecebidoNoAno") or 0
        conferencia = ""
        if autores and abs(soma_autores - recebido) > 0.005:
            conferencia = aviso(
                f"<b>Divergência visível:</b> a soma por autor "
                f"({brl(soma_autores)}) não fecha com o recebido no ano "
                f"({brl(recebido)}), diferença de "
                f"{brl(abs(soma_autores - recebido))}. Os dois números ficam "
                "como publicados até a fonte esclarecer.")
        corpo = (
            f"<p class='meta'><a href='../../favorecidos/'>Favorecidos de "
            f"emendas</a> · CNPJ {esc(_cnpj_formatado(digitos))}</p>"
            f"<h1>{esc(nome_publico(f.get('nome')))}</h1>"
            f"<p>{esc(f.get('naturezaJuridica') or 'Natureza jurídica não informada na fonte')} · "
            f"sede em {esc(f.get('municipio') or 'município não informado')}/"
            f"{esc(f.get('uf') or 'UF não informada')} (sede do favorecido, "
            "não necessariamente o destino final do gasto).</p>"
            + cartoes([
                (brl(recebido), "recebido em pagamentos de emendas no ano "
                                "(inclui emenda de ano anterior paga no ano)"),
                (num(f.get("pagamentos")), "pagamentos no ano"),
                (pct(recebido, base_total or 0, 2),
                 "do total pago a favorecidos no ano"),
                (num(len(autores)), "autores ligados aos pagamentos"),
            ])
            + conferencia
            + "<h2>Autores ligados aos pagamentos</h2>"
              "<p>Autor coletivo (bancada ou comissão) não é atribuído a um "
              "parlamentar individual. O valor por autor é o que a fonte "
              "liga a este favorecido no corte de pagamentos do ano.</p>"
            + (tabela(["Autor", "Tipo", "Pagamentos", "Valor"], linhas,
                      valores=(2, 3)) if linhas else
               aviso("<b>Não verificado:</b> a base local não liga autores a "
                     "este favorecido neste corte."))
            + aviso("<b>Não verificado:</b> sócios e responsáveis pela "
                    "empresa (nome de sócio não é publicado sem aprovação "
                    "expressa) e o destino final de cada pagamento, que este "
                    "corte da fonte não detalha. Valor alto é sinal de "
                    "atenção, não irregularidade."))
        geradas.append(gravar(
            f"favorecido/{digitos}", nome_publico(f.get("nome")), corpo,
            rodape_padrao(f"{fonte}; coleta de {data_br(coletado)}"),
            "favorecidos"))
    return geradas


def pagina_cidades(lista_mun, resumo_mun):
    # emendas ligáveis a um município pelo código IBGE registrado na fonte
    por_ibge = {}
    total_emendas, com_ibge = 0, 0
    for padrao in ("emendas/2026/autores/*.json", "emendas/2026/coletivos/*.json"):
        for caminho in sorted(glob.glob(str(DADOS / padrao))):
            with open(caminho, encoding="utf-8") as f:
                d = json.load(f)
            for e in d.get("emendas") or []:
                total_emendas += 1
                ibge = e.get("municipioIbge")
                if not ibge:
                    continue
                com_ibge += 1
                reg = por_ibge.setdefault(str(ibge), {
                    "emendas": 0, "empenhado": 0.0, "pago": 0.0, "autores": set()})
                reg["emendas"] += 1
                reg["empenhado"] += e.get("empenhado") or 0
                reg["pago"] += e.get("pago") or 0
                if d.get("nome"):
                    reg["autores"].add(d["nome"])
    dados_js = []
    for m in lista_mun:
        reg = por_ibge.get(m["ibge"])
        dados_js.append({
            "nome": m["nome"], "uf": m["uf"], "ibge": m["ibge"],
            "pop": m["populacao"],
            "url": f"../municipio/{m['uf'].lower()}-{m['slug']}/",
            "emendas": reg["emendas"] if reg else None,
            "empenhado": round(reg["empenhado"], 2) if reg else None,
            "pago": round(reg["pago"], 2) if reg else None,
            "autores": len(reg["autores"]) if reg else None,
        })
    sem_ibge = total_emendas - com_ibge
    corpo = (
        "<h1>Minha cidade</h1>"
        f"<p>Busque entre os {num(len(lista_mun))} municípios da lista do "
        "IBGE e abra a página da sua cidade. Ao lado, quando a fonte liga a "
        "emenda a um município pelo código IBGE, mostramos o resumo dessas "
        "emendas de 2026.</p>"
        + aviso(
            f"<b>Cobertura declarada:</b> de {num(total_emendas)} emendas de "
            f"2026 coletadas, só {num(com_ibge)} trazem código IBGE de um "
            f"município na fonte, alcançando {num(len(por_ibge))} cidades. "
            f"As outras {num(sem_ibge)} têm localidade múltipla, estadual ou "
            "nacional e não são atribuíveis a uma cidade sem inventar "
            "rateio. Cidade sem emenda ligável aparece como <b>não "
            "verificado</b> neste recorte — não é zero emenda, é ausência de "
            "ligação na fonte. Empenhado e pago são etapas diferentes e não "
            "se somam.")
        + "<div class='busca-linha'><input id='busca-cidade' type='search' "
          "placeholder='Buscar município ou UF…' aria-label='Buscar município'>"
          "</div><div class='resultado' id='resultado-cidade' "
          "aria-live='polite'><p class='nota'>Digite o nome da cidade para "
          "buscar. A busca roda no seu navegador, sobre a lista embutida "
          "nesta página.</p></div>"
        + "<script>var CIDADES=" + json.dumps(dados_js, ensure_ascii=False) + ";"
          "function semAcento(s){return s.normalize('NFD')"
          ".replace(/[\\u0300-\\u036f]/g,'').toLowerCase();}"
          "function brl(v){return v.toLocaleString('pt-BR',"
          "{style:'currency',currency:'BRL'});}"
          "var entrada=document.getElementById('busca-cidade');"
          "var saida=document.getElementById('resultado-cidade');"
          "entrada.addEventListener('input',function(){"
          "var q=semAcento(entrada.value.trim());saida.textContent='';"
          "if(q.length<2){var p=document.createElement('p');p.className='nota';"
          "p.textContent='Digite ao menos duas letras.';saida.appendChild(p);return;}"
          "var achadas=CIDADES.filter(function(c){"
          "return semAcento(c.nome).indexOf(q)>=0||c.uf.toLowerCase()===q;})"
          ".slice(0,30);"
          "if(!achadas.length){var p2=document.createElement('p');"
          "p2.className='nota';p2.textContent='Nenhum município encontrado "
          "com esse nome na lista do IBGE.';saida.appendChild(p2);return;}"
          "var ul=document.createElement('ul');ul.className='lista';"
          "achadas.forEach(function(c){var li=document.createElement('li');"
          "var a=document.createElement('a');a.href=c.url;"
          "a.textContent=c.nome+'/'+c.uf;li.appendChild(a);"
          "var meta=document.createElement('span');meta.className='meta';"
          "var texto=' · IBGE '+c.ibge;"
          "if(c.pop)texto+=' · '+c.pop.toLocaleString('pt-BR')+' habitantes (estimativa IBGE)';"
          "if(c.emendas){texto+=' · '+c.emendas+' emenda(s) ligável(is) em 2026: '"
          "+brl(c.empenhado)+' empenhado, '+brl(c.pago)+' pago, '"
          "+c.autores+' autor(es)';}"
          "else{texto+=' · emendas ligáveis: não verificado neste recorte "
          "(sem código IBGE na fonte)';}"
          "meta.textContent=texto;li.appendChild(meta);ul.appendChild(li);});"
          "saida.appendChild(ul);});</script>")
    return gravar("cidades", "Minha cidade", corpo,
                  rodape_padrao("IBGE (lista e população estimada dos "
                                "municípios) e CGU (emendas de 2026)"),
                  "cidades")


# ── hub / main ────────────────────────────────────────────────────────────

def pagina_explore():
    secoes = [
        ("Comparar", "../comparar/", "Parlamentares lado a lado, com a mesma régua."),
        ("Voos", "../voos/", "Passagens e deslocamentos na cota, por parlamentar."),
        ("Equipes", "../equipes/", "Quem trabalha nos gabinetes, em agregado."),
        ("Panorama", "../panorama/", "A cota das duas Casas em visão ampla."),
        ("Bússola de gastos", "../bussola/", "Para onde vai o dinheiro, por categoria e destino."),
        ("Favorecidos", "../favorecidos/", "Quem recebeu pagamentos de emendas no ano, só com CNPJ."),
        ("Minha cidade", "../cidades/", "Busque seu município e veja o que a fonte liga a ele."),
        ("Assembleias estaduais", "../estaduais/", "Cobertura declarada, estado a estado."),
        ("Executivo", "../executivo/", "Cartão corporativo da Presidência, mês a mês."),
        ("Viagens do governo", "../viagens-gov/", "Diárias, passagens e destinos da Presidência."),
        ("Salários", "../salarios/", "Subsídios e teto de referência, sem nome de servidor."),
        ("Quanto custa, em escala", "../quanto/", "A cota traduzida em equivalências internas."),
        ("Roleta", "../roleta/", "Um parlamentar sorteado sem curadoria, direto para a ficha."),
        ("Sobre e metodologia", "../sobre/", "Fontes, conferência, limites e correções."),
        ("Dúvidas", "../duvidas/", "Cota, categorias, defasagem, emendas e ICP explicados."),
        ("ICP por base", "../icp/", "Nota de conferência de cada base, com o motivo."),
        ("Alertas PNCP", "../alertas/", "Sinais de atenção em contratações públicas."),
        ("Dados abertos (CSV)", "../dados/", "As bases em arquivo reutilizável, CC BY 4.0."),
    ]
    cartoes_html = "".join(
        f'<a class="cartao" href="{esc(url)}"><div class="titulo">{esc(t)}</div>'
        f'<div class="rot">{esc(d)}</div></a>' for t, url, d in secoes)
    corpo = ("<h1>Explore além da cota</h1>"
             "<p>A cota é só a porta de entrada. Daqui dá para seguir o "
             "dinheiro até quem recebeu, olhar o Executivo, comparar casas "
             "e estados, entender a escala do gasto e ler como cada número "
             "foi conferido. Onde a fonte não publica, a página diz "
             "<b>não verificado</b> e o motivo — nunca zero disfarçado.</p>"
             f'<div class="grade">{cartoes_html}</div>')
    return gravar("explore", "Explore além da cota", corpo,
                  rodape_padrao("fontes oficiais de cada seção, declaradas "
                                "na página de destino"), "explorar")


def main():
    parlamentares, ctx = parlamentares_com_cota()
    lista_mun, resumo_mun = municipios()
    geradas = [
        pagina_explore(),
        pagina_sobre(),
        pagina_duvidas(ctx),
        pagina_salarios(),
        pagina_quanto(ctx, lista_mun, resumo_mun),
        pagina_roleta(parlamentares),
        pagina_estaduais(),
        pagina_executivo(),
        pagina_viagens_gov(),
    ]
    pagina_fav, top200 = pagina_favorecidos()
    geradas.append(pagina_fav)
    base_fav = carregar("emendas/2026/favorecidos.json") or {}
    geradas += paginas_favorecido(
        top200, base_fav.get("totalRecebidoNoAno"),
        base_fav.get("fonte") or "Portal da Transparência (CGU)",
        base_fav.get("coletadoEm"))
    geradas.append(pagina_cidades(lista_mun, resumo_mun))
    print(f"gerar_explorar: {len(geradas)} páginas em site/ "
          f"({len(top200)} fichas de favorecido, "
          f"{len(parlamentares)} parlamentares na roleta, "
          f"{len(lista_mun)} municípios na busca)")
    for g in geradas:
        if not g.startswith("favorecido/"):
            print(f"  site/{g}index.html")


if __name__ == "__main__":
    main()
