#!/usr/bin/env python3
"""Gera as páginas dos municípios (V1.1) a partir de dados/municipios/.

Saídas (site/ é gerado, fora do versionamento):
- site/municipios/index.html — busca por nome/UF + grade por UF com cobertura
- site/municipio/<uf>-<slug>/index.html — uma página por município (5.570)
- site/municipios-busca.json — índice leve de busca (nome, UF, url)
- site/dados/municipios.csv — mesmo padrão dos outros CSVs (gerar_csvs.py):
  ausência é "nao_verificado" com motivo, nunca zero; sem CPF.

Layout único via scripts/layout.py (pagina). Cada bloco traz fonte e data.
Município de MS linka a profundidade do Cofre Aberto MS. Sinal de atenção
nunca é chamado de fraude; percentual abaixo do mínimo constitucional no
bimestre é fato do período (o mínimo é anual), dito como tal.
Datas em America/Campo_Grande.
"""
import csv
import io
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from layout import esc, pagina  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DADOS = ROOT / "dados" / "municipios"
SITE = ROOT / "site"
AGORA = datetime.now(ZoneInfo("America/Campo_Grande"))
CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
NOME_PROIBIDO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)
RODAPE = ("Cofre Aberto Brasil — camada básica dos municípios. Fontes oficiais: IBGE "
          "(lista e população), SICONFI/Tesouro Nacional (RREO e RGF) e TSE "
          "(eleitos de 2024). Divergência visível sem tolerância; ausência de dado é "
          "\"não verificado\" com motivo, nunca zero.")


def ler(caminho):
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else None


def carregar():
    municipios = []
    for f in sorted((DADOS / "lista").glob("??.json")):
        municipios.extend(ler(f)["municipios"])
    siconfi, eleitos = {}, {}
    for f in sorted((DADOS / "siconfi").glob("??.json")):
        siconfi.update((ler(f) or {}).get("municipios") or {})
    for f in sorted((DADOS / "eleitos").glob("??.json")):
        eleitos.update((ler(f) or {}).get("municipios") or {})
    cobertura = ler(DADOS / "siconfi" / "cobertura.json") or {}
    resumo_lista = ler(DADOS / "lista" / "resumo.json") or {}
    return municipios, siconfi, eleitos, cobertura, resumo_lista


def brl(v):
    if v is None:
        return "não verificado"
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pct(v):
    return "não verificado" if v is None else f"{v:.2f}".replace(".", ",") + "%"


def num(v):
    return "" if v is None else f"{v:.2f}"


def data_br(iso):
    if not iso:
        return "não verificado"
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y")
    except ValueError:
        return iso


def linha(rotulo, valor):
    return f'<div class="linha"><span>{esc(rotulo)}</span><b>{esc(valor)}</b></div>'


def nao_verificado(motivo):
    return f'<div class="aviso"><b>Não verificado.</b> {esc(motivo)}</div>'


def bloco_minimo(titulo, bloco, motivo):
    if not bloco:
        return (f"<h3>{esc(titulo)}</h3>" +
                nao_verificado(motivo or "a fonte não entregou este bloco"))
    return (f"<h3>{esc(titulo)}</h3>"
            + linha("Valor apurado até o bimestre", brl(bloco.get("valorApurado")))
            + linha("Percentual aplicado até o bimestre (declarado pela fonte)",
                    pct(bloco.get("percentualAplicadoDeclarado")))
            + linha("Mínimo constitucional do exercício",
                    pct(bloco.get("percentualMinimo")))
            + '<p class="meta">O mínimo é anual: percentual abaixo dele num bimestre '
              'intermediário não é, sozinho, descumprimento. Percentual declarado pelo '
              'município ao SICONFI; o Anexo 14 não publica a base de cálculo, então '
              'não é recomputável nesta base.</p>')


def bloco_siconfi(registro):
    if registro is None:
        return ("<h2>Receita, despesa e limites (SICONFI)</h2>" + nao_verificado(
            "a coleta do SICONFI ainda não rodou para este município (rodízio por UF); "
            "ausência de coleta nunca é zero"))
    rreo, rgf = registro.get("rreo") or {}, registro.get("rgf") or {}
    partes = ["<h2>Receita, despesa e limites (SICONFI)</h2>"]
    if rreo.get("status", "").startswith("entregue"):
        partes.append(
            f'<p class="nota">{esc(rreo["demonstrativo"])}, {rreo["bimestre"]}º bimestre de '
            f'{rreo["exercicio"]}, coletado em {data_br(registro.get("coletadoEm"))} '
            f'(America/Campo_Grande). <a href="{esc(rreo.get("fonteUrl"))}" target="_blank" '
            f'rel="noopener">Consulta na fonte oficial</a>.</p>'
            + linha("Receita realizada até o bimestre", brl(rreo.get("receitaRealizada")))
            + linha("Despesa empenhada até o bimestre", brl(rreo.get("despesaEmpenhada")))
            + linha("Despesa liquidada até o bimestre", brl(rreo.get("despesaLiquidada")))
            + linha("Despesa paga até o bimestre", brl(rreo.get("despesaPaga")))
            + linha("Receita corrente líquida (12 meses)",
                    brl(rreo.get("receitaCorrenteLiquida"))))
        motivo = rreo.get("motivoParcial")
        partes.append(bloco_minimo("Saúde — mínimo de 15%", rreo.get("saude"),
                                   rreo.get("saudeMotivo") or motivo))
        partes.append(bloco_minimo("Educação — mínimo de 25%", rreo.get("educacao"),
                                   rreo.get("educacaoMotivo") or motivo))
        partes.append(bloco_minimo("FUNDEB — mínimo de 70% na remuneração dos "
                                   "profissionais da educação",
                                   rreo.get("fundeb"), rreo.get("fundebMotivo") or motivo))
    else:
        partes.append(nao_verificado(rreo.get("motivo") or registro.get("motivo") or
                                     "sem entrega no SICONFI"))
    partes.append("<h3>Pessoal e endividamento (RGF, Poder Executivo)</h3>")
    if rgf.get("status") == "entregue":
        pessoal, divida = rgf.get("pessoal") or {}, rgf.get("divida") or {}
        partes.append(
            f'<p class="nota">{esc(rgf["demonstrativo"])}, {esc(rgf["periodo"])} de '
            f'{rgf["exercicio"]}. <a href="{esc(rgf.get("fonteUrl"))}" target="_blank" '
            f'rel="noopener">Consulta na fonte oficial</a>. Percentuais recomputados dos '
            f'valores e confrontados com os declarados; divergência, se houver, fica '
            f'visível em <code>dados/municipios/siconfi/conferencia.json</code>.</p>'
            + linha("Despesa total com pessoal (12 meses)",
                    brl(pessoal.get("despesaTotal12Meses")))
            + linha("Pessoal sobre a RCL ajustada (declarado)",
                    pct(pessoal.get("percentualRclDeclarado")))
            + linha("Limite máximo de pessoal (54% da RCL ajustada)",
                    brl(pessoal.get("limiteMaximoValor")))
            + linha("Limite prudencial de pessoal", brl(pessoal.get("limitePrudencialValor"))))
        if divida:
            partes.append(
                linha("Dívida consolidada líquida",
                      brl(divida.get("dividaConsolidadaLiquida")))
                + linha("Dívida sobre a RCL ajustada (declarado)",
                        pct(divida.get("percentualRclDeclarado")))
                + linha("Limite de endividamento (Senado, 120% da RCL ajustada)",
                        brl(divida.get("limiteSenadoValor"))))
        else:
            partes.append(nao_verificado(rgf.get("dividaMotivo") or
                                         "dívida não consta no demonstrativo entregue"))
    else:
        partes.append(nao_verificado(rgf.get("motivo") or "sem entrega de RGF no SICONFI"))
    return "".join(partes)


def bloco_eleitos(registro):
    partes = ["<h2>Eleitos em 2024 (TSE)</h2>"]
    if not registro or not registro.get("prefeito"):
        motivo = ("nenhum prefeito consta como eleito no arquivo oficial do TSE "
                  "(consulta_cand_2024) para este município — eleição anulada, "
                  "suplementar fora do arquivo ou distrito sem eleição municipal")
        partes.append(nao_verificado(motivo))
        if not registro or not registro.get("vereadores"):
            return "".join(partes)
    else:
        prefeito, vice = registro["prefeito"], registro.get("vice")
        partes.append(
            f'<p class="nota">Resultado da eleição de {esc(registro.get("dataEleicao"))} '
            f'({esc(registro.get("eleicao"))}), como publicado pelo TSE — não é '
            f'necessariamente quem está no cargo hoje.</p>'
            + linha("Prefeito eleito", f"{prefeito['nome']} ({prefeito['partido']})")
            + linha("Vice-prefeito eleito",
                    f"{vice['nome']} ({vice['partido']})" if vice else "não verificado"))
    vereadores = registro.get("vereadores") or []
    if vereadores:
        itens = "".join(f"<li>{esc(v['nome'])} <span class=\"meta\">({esc(v['partido'])})"
                        f"</span></li>" for v in vereadores)
        partes.append(f"<h3>Vereadores eleitos ({len(vereadores)})</h3>"
                      f'<ul class="lista">{itens}</ul>')
    partes.append('<p class="meta">Fonte: TSE, consulta_cand_2024 '
                  '(cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand). '
                  'Só nome, nome de urna e partido; sem CPF.</p>')
    return "".join(partes)


def pagina_municipio(m, registro_siconfi, registro_eleitos, resumo_lista):
    pop = m.get("populacao") or {}
    corpo = [f'<p class="meta"><a href="../../municipios/">Municípios</a> · {esc(m["uf"])}</p>',
             f"<h1>{esc(m['nome'])} — {esc(m['uf'])}</h1>",
             '<div class="grade">'
             f'<div class="cartao"><div class="num">{esc(m["ibge"])}</div>'
             f'<div class="rot">código IBGE</div></div>'
             f'<div class="cartao"><div class="num">'
             f'{pop["valor"]:,}</div>'.replace(",", ".") +
             f'<div class="rot">habitantes — estimativa IBGE {pop.get("ano")}</div></div>'
             "</div>"]
    if m["uf"] == "MS":
        corpo.append('<div class="aviso">Mato Grosso do Sul é o estado-modelo: '
                     'prefeitura, câmara, vereadores e notas em profundidade no '
                     '<a href="https://cofreabertoms.com.br" target="_blank" '
                     'rel="noopener">Cofre Aberto MS</a>.</div>')
    corpo.append(bloco_siconfi(registro_siconfi))
    corpo.append(bloco_eleitos(registro_eleitos))
    corpo.append(f'<p class="meta">Lista e população: IBGE, coletado em '
                 f'{data_br(resumo_lista.get("coletadoEm"))}. Página gerada em '
                 f'{AGORA.strftime("%d/%m/%Y às %H:%M")} (America/Campo_Grande).</p>')
    return pagina(f"{m['nome']} ({m['uf']})", "".join(corpo), RODAPE, prefixo="../../",
                  ativo="municipios")


def pagina_indice(municipios, cobertura, resumo_lista):
    por_uf = cobertura.get("porUf") or {}
    cartoes = []
    for uf in sorted(por_uf):
        c = por_uf[uf]
        cartoes.append(
            f'<div class="cartao"><div class="num">{esc(uf)}</div>'
            f'<div class="rot">{c["municipios"]} municípios<br>'
            f'SICONFI: {c["comEntregaRreo"]} com entrega de '
            f'{c["tentados"]} tentados<br>'
            f'{c["aguardandoRodizio"]} aguardando rodízio</div></div>')
    total = cobertura.get("totalMunicipios", len(municipios))
    corpo = f"""
<h1>Municípios do Brasil</h1>
<p class="nota">Camada básica dos <b>{total}</b> municípios: receita, despesa, pessoal,
saúde, educação e limites do SICONFI (Tesouro Nacional), eleitos de 2024 do TSE e
população do IBGE. Coleta do SICONFI em rodízio por UF:
<b>{cobertura.get('comEntregaRreo', 0)}</b> municípios com entrega de
<b>{cobertura.get('tentados', 0)}</b> tentados até aqui;
{cobertura.get('aguardandoRodizio', 0)} aguardando rodízio — ausência de coleta é
"não verificado" com motivo, nunca zero. Lista IBGE coletada em
{data_br(resumo_lista.get('coletadoEm'))}; cobertura gerada em
{data_br(cobertura.get('geradoEm'))} (America/Campo_Grande).</p>
<p><input id="busca" type="search" placeholder="Buscar município ou UF…"
aria-label="Buscar município" style="width:100%;padding:12px;border-radius:8px;
border:1px solid var(--border);background:var(--surface-2);color:var(--ink);font:inherit"></p>
<ul class="lista" id="resultados"></ul>
<h2>Cobertura por UF</h2>
<div class="grade">{''.join(cartoes)}</div>
<p class="nota">Dados em arquivo: <a href="../dados/municipios.csv">municipios.csv</a>
(CC BY 4.0, citando a fonte oficial de cada bloco). Mato Grosso do Sul em
profundidade no <a href="https://cofreabertoms.com.br" target="_blank"
rel="noopener">Cofre Aberto MS</a>.</p>
<script>
var indice=null;
function norm(s){{return s.normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase();}}
document.getElementById('busca').addEventListener('input',function(){{
  var q=norm(this.value.trim()), ul=document.getElementById('resultados');
  if(q.length<2){{ul.innerHTML='';return;}}
  function mostrar(){{
    var achados=indice.filter(function(m){{return norm(m.nome).indexOf(q)>=0||m.uf.toLowerCase()===q;}}).slice(0,50);
    ul.innerHTML=achados.map(function(m){{return '<li><a href="../'+m.url+'">'+m.nome+' — '+m.uf+'</a></li>';}}).join('')
      ||'<li>Nenhum município encontrado.</li>';
  }}
  if(indice){{mostrar();}}else{{
    fetch('../municipios-busca.json').then(function(r){{return r.json();}})
      .then(function(j){{indice=j;mostrar();}});
  }}
}});
</script>
"""
    return pagina("Municípios", corpo, RODAPE, prefixo="../", ativo="municipios")


def gravar_csv(municipios, siconfi, eleitos, cobertura):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["ibge", "nome", "uf", "populacao_estimada", "populacao_ano",
                "siconfi_status", "rreo_exercicio", "rreo_bimestre", "receita_realizada",
                "despesa_empenhada", "despesa_liquidada", "despesa_paga",
                "receita_corrente_liquida", "saude_percentual_declarado",
                "educacao_percentual_declarado", "fundeb_percentual_declarado",
                "rgf_exercicio", "rgf_periodo", "pessoal_12_meses",
                "pessoal_percentual_rcl_declarado", "pessoal_limite_maximo_valor",
                "divida_consolidada_liquida", "divida_percentual_rcl_declarado",
                "prefeito_eleito_2024", "prefeito_partido", "vereadores_eleitos_qtd",
                "motivo_nao_verificado", "coleta_siconfi_em", "gerado_em"])
    gerado = AGORA.strftime("%Y-%m-%dT%H:%M:%S-04:00")
    for m in sorted(municipios, key=lambda x: (x["uf"], x["nome"])):
        r = siconfi.get(m["ibge"])
        e = eleitos.get(m["ibge"]) or {}
        pop = m.get("populacao") or {}
        if r is None:
            status, motivo = "nao_verificado", "coleta SICONFI ainda não rodou (rodízio por UF)"
            rreo = rgf = pessoal = divida = {}
        else:
            status = r["status"]
            rreo, rgf = r.get("rreo") or {}, r.get("rgf") or {}
            pessoal, divida = rgf.get("pessoal") or {}, rgf.get("divida") or {}
            motivo = r.get("motivo") or rreo.get("motivo") or rreo.get("motivoParcial") or ""
        prefeito = e.get("prefeito") or {}
        w.writerow([m["ibge"], m["nome"], m["uf"], pop.get("valor", ""), pop.get("ano", ""),
                    status, rreo.get("exercicio", ""), rreo.get("bimestre", ""),
                    num(rreo.get("receitaRealizada")), num(rreo.get("despesaEmpenhada")),
                    num(rreo.get("despesaLiquidada")), num(rreo.get("despesaPaga")),
                    num(rreo.get("receitaCorrenteLiquida")),
                    num((rreo.get("saude") or {}).get("percentualAplicadoDeclarado")),
                    num((rreo.get("educacao") or {}).get("percentualAplicadoDeclarado")),
                    num((rreo.get("fundeb") or {}).get("percentualAplicadoDeclarado")),
                    rgf.get("exercicio", ""), rgf.get("periodo", ""),
                    num(pessoal.get("despesaTotal12Meses")),
                    num(pessoal.get("percentualRclDeclarado")),
                    num(pessoal.get("limiteMaximoValor")),
                    num(divida.get("dividaConsolidadaLiquida")),
                    num(divida.get("percentualRclDeclarado")),
                    prefeito.get("nome", ""), prefeito.get("partido", ""),
                    len(e.get("vereadores") or []) if e else "",
                    motivo, (r or {}).get("coletadoEm", ""), gerado])
    texto = buf.getvalue()
    # nome reservado do projeto é omitido na coleta, mesmo em eleito
    # homônimo; se vazar até aqui, aborta em vez de publicar
    if NOME_PROIBIDO.search(texto):
        raise SystemExit("nome proibido no CSV de municípios; geração abortada")
    if CPF.search(texto):
        raise SystemExit("CPF no CSV de municípios; geração abortada")
    destino = SITE / "dados"
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "municipios.csv").write_text(texto, encoding="utf-8")
    return len(municipios)


def main():
    inicio = time.time()
    municipios, siconfi, eleitos, cobertura, resumo_lista = carregar()
    if not municipios:
        sys.exit("lista vazia: rode antes scripts/coletar_municipios.py lista")
    busca, bytes_total = [], 0
    for m in municipios:
        url = f"municipio/{m['uf'].lower()}-{m['slug']}/"
        html = pagina_municipio(m, siconfi.get(m["ibge"]), eleitos.get(m["ibge"]),
                                resumo_lista)
        if CPF.search(html) or NOME_PROIBIDO.search(html):
            raise SystemExit(f"CPF/nome proibido na página de {m['nome']}/{m['uf']}")
        destino = SITE / url
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "index.html").write_text(html, encoding="utf-8")
        bytes_total += len(html.encode("utf-8"))
        busca.append({"nome": m["nome"], "uf": m["uf"], "url": url})
    indice = pagina_indice(municipios, cobertura, resumo_lista)
    (SITE / "municipios").mkdir(parents=True, exist_ok=True)
    (SITE / "municipios" / "index.html").write_text(indice, encoding="utf-8")
    bytes_total += len(indice.encode("utf-8"))
    busca.sort(key=lambda x: (x["uf"], x["nome"]))
    texto_busca = json.dumps(busca, ensure_ascii=False, separators=(",", ":"))
    (SITE / "municipios-busca.json").write_text(texto_busca, encoding="utf-8")
    linhas = gravar_csv(municipios, siconfi, eleitos, cobertura)
    print(f"municípios: {len(municipios)} páginas + índice em {time.time() - inicio:.1f}s; "
          f"HTML {bytes_total / 1e6:.1f} MB; busca {len(texto_busca) / 1024:.0f} KB; "
          f"CSV {linhas} linhas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
