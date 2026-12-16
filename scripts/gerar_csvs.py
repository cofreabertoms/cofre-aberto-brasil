#!/usr/bin/env python3
"""Gera os CSVs das bases publicadas em site/dados/ + página índice.

Lê só dados já coletados em dados/ (nada é coletado aqui). Dados compilados
em CC BY 4.0 com citação da fonte (LICENSE.md). Sem CPF: documento de
fornecedor só entra quando é CNPJ; CPF mascarado embutido em nome/detalhe é
removido e a saída é conferida antes de gravar. Divergência fica visível em
coluna própria, sem tolerância. Ausência é "não verificado" com motivo,
nunca zero. Datas em America/Campo_Grande.
"""
import csv
import glob
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerar_fichas import AGORA, DADOS, SITE, esc, pagina

DESTINO = SITE / "dados"
CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}|\d{3}\.\d{3}\.\d{3}\s*-\s*\*{2}")
CPF_EMBUTIDO = re.compile(r"[\s\-–]*\*{3}\.?\d{3}\.?\d{3}-?\*{2}|\d{3}\.\d{3}\.\d{3}-\d{2}")
CNPJ = re.compile(r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$")
GERADO_EM = AGORA.strftime("%Y-%m-%dT%H:%M:%S-04:00")


_NOME_RESERVADO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)


def limpar(texto):
    texto = CPF_EMBUTIDO.sub("", str(texto or "")).strip(" -–")
    return _NOME_RESERVADO.sub("(nome omitido)", texto)


def limpar_fornecedor(texto):
    texto = limpar(texto)
    return "Fornecedor (nome omitido)" if "(nome omitido)" in texto else texto


def cnpj(valor):
    v = str(valor or "").strip()
    return v if CNPJ.match(v) else ""


def num(valor):
    return "" if valor is None else f"{valor:.2f}"


def carregar(rel):
    p = DADOS / rel
    return json.load(open(p, encoding="utf-8")) if p.exists() else None


ARQUIVOS = []  # (nome, linhas_dados, descrição, cobertura)


def gravar(nome, cabecalho, linhas, descricao, cobertura):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cabecalho)
    w.writerows(linhas)
    texto = buf.getvalue()
    if CPF.search(texto):
        raise SystemExit(f"CPF encontrado no CSV {nome}; geração abortada")
    DESTINO.mkdir(parents=True, exist_ok=True)
    (DESTINO / nome).write_text(texto, encoding="utf-8")
    ARQUIVOS.append((nome, len(linhas), descricao, cobertura))
    print(f"{nome}: {len(linhas)} linhas")


def senadores():
    base = carregar("senado/senadores.json")
    if not base:
        return
    coleta = base.get("ultimaAtualizacao") or ""
    notas_por_id = {}
    for f in sorted(glob.glob(str(DADOS / "senado/notas/??.json"))):
        d = json.load(open(f, encoding="utf-8"))
        for pid, notas in d["parlamentares"].items():
            notas_por_id.setdefault(str(pid), []).extend(notas)
    por_id = {str(s["id"]): s for s in base["senadores"]}
    linhas, cats, notas_csv = [], [], []
    for s in sorted(base["senadores"], key=lambda x: (x["uf"], x["nome"])):
        notas = notas_por_id.get(str(s["id"]), [])
        soma = round(sum(n["valor"] for n in notas), 2)
        declarado = s.get("cotaGastaAno")
        if declarado is None:
            status, dif = "nao_verificado", ""
        else:
            dif = round(soma - declarado, 2)
            status = "divergencia" if dif != 0 else "confere"
        linhas.append([s["id"], s["nome"], s.get("partido") or "", s["uf"], 2026,
                       num(declarado), num(soma) if notas else "", num(dif) if dif != "" else "",
                       len(notas), status,
                       "sem cota na base coletada" if declarado is None else "",
                       coleta, GERADO_EM])
        for categoria, valor in sorted((s.get("ceaps") or {}).items()):
            cats.append([s["id"], s["nome"], s["uf"], categoria, num(valor), coleta])
        for n in notas:
            notas_csv.append([s["id"], s["nome"], s["uf"], n.get("data") or "",
                              limpar(n.get("categoria")), limpar_fornecedor(n.get("fornecedor")),
                              cnpj(n.get("cnpjCpf")), limpar(n.get("doc")),
                              limpar(n.get("tipoDocumento")), num(n.get("valor")),
                              limpar(n.get("detalhamento")), coleta])
    gravar("senadores-cota-2026.csv",
           ["id_senado", "nome", "partido", "uf", "ano", "cota_declarada_fonte",
            "soma_notas_lidas", "diferenca_notas_menos_declarado", "notas_qtd",
            "conferencia", "motivo_nao_verificado", "coleta_em", "gerado_em"],
           linhas, "Cota CEAPS 2026 por senador: declarado na fonte × soma das notas lidas, divergência visível.",
           f"{len(linhas)} senadores na base; coleta {coleta} (America/Campo_Grande)")
    gravar("senadores-categorias-2026.csv",
           ["id_senado", "nome", "uf", "categoria", "valor_declarado_fonte", "coleta_em"],
           cats, "Cota CEAPS 2026 por senador e categoria, como declarada pela fonte.",
           f"{len(base['senadores'])} senadores; coleta {coleta}")
    gravar("senadores-notas-2026.csv",
           ["id_senado", "nome", "uf", "data", "categoria", "fornecedor", "cnpj_fornecedor",
            "documento", "tipo_documento", "valor", "detalhamento", "coleta_em"],
           notas_csv, "Notas da CEAPS 2026 uma a uma. Fornecedor pessoa física sem CPF (coluna de CNPJ vazia).",
           f"{len(notas_csv)} notas de {len(por_id)} senadores; coleta {coleta}")


def deputados():
    base = carregar("deputados.json")
    if not base:
        return
    ceap, ufs, coleta_ceap = {}, set(), ""
    for f in sorted(glob.glob(str(DADOS / "ceap/2026/??.json"))):
        d = json.load(open(f, encoding="utf-8"))
        ufs.add(d["uf"]); coleta_ceap = d.get("ultimaAtualizacao") or coleta_ceap
        for pid, dep in d["deputados"].items():
            ceap[str(pid)] = dep
    motivo = ("nenhuma nota no arquivo anual oficial da CEAP na coleta mais "
              "recente; a fonte não informa o motivo"
              if len(ufs) >= 27 else
              "coleta nacional da CEAP ainda não rodou nesta base; cota detalhada "
              f"coletada só de {', '.join(sorted(ufs)) or 'nenhuma UF'}")
    linhas, cats, notas_csv = [], [], []
    for d in sorted(base["deputados"], key=lambda x: (x["uf"], x["nome"])):
        c = ceap.get(str(d["id"]))
        if c:
            dif = round(c["total"] - c["totalDeclaradoFonte"], 2) \
                if c.get("totalDeclaradoFonte") is not None else ""
            linhas.append([d["id"], d["nome"], d.get("partido") or "", d["uf"], 2026,
                           num(c.get("totalDeclaradoFonte")), num(c["total"]),
                           num(dif) if dif != "" else "", c.get("totalNotas", ""),
                           "divergencia" if dif not in ("", 0) else "confere", "",
                           coleta_ceap, GERADO_EM])
            for cat in c.get("categorias", []):
                cats.append([d["id"], d["nome"], d["uf"], limpar(cat["categoria"]),
                             num(cat["valor"]), coleta_ceap])
            for n in c.get("notas", []):
                notas_csv.append([d["id"], d["nome"], d["uf"], n.get("data") or "",
                                  limpar(n.get("categoria")), limpar_fornecedor(n.get("fornecedor")),
                                  cnpj(n.get("cnpj")), limpar(n.get("doc")),
                                  num(n.get("valor")), n.get("urlNotaFiscal") or "",
                                  coleta_ceap])
        else:
            linhas.append([d["id"], d["nome"], d.get("partido") or "", d["uf"], 2026,
                           "", "", "", "", "nao_verificado", motivo, "", GERADO_EM])
    cobertura = (f"{len(base['deputados'])} deputados na base; CEAP detalhada de "
                 f"{len(ceap)} ({', '.join(sorted(ufs))}), coleta {coleta_ceap}; "
                 "demais como não verificado, nunca zero")
    gravar("deputados-cota-2026.csv",
           ["id_camara", "nome", "partido", "uf", "ano", "cota_declarada_fonte",
            "soma_notas_lidas", "diferenca_notas_menos_declarado", "notas_qtd",
            "conferencia", "motivo_nao_verificado", "coleta_em", "gerado_em"],
           linhas, "Deputados federais e cota CEAP 2026 onde coletada, com cobertura declarada.", cobertura)
    gravar("deputados-ceap-categorias-2026.csv",
           ["id_camara", "nome", "uf", "categoria", "valor", "coleta_em"],
           cats, "CEAP 2026 por deputado e categoria (só UFs com coleta detalhada).", cobertura)
    gravar("deputados-ceap-notas-2026.csv",
           ["id_camara", "nome", "uf", "data", "categoria", "fornecedor", "cnpj_fornecedor",
            "documento", "valor", "url_documento_oficial", "coleta_em"],
           notas_csv, "Notas da CEAP 2026 uma a uma, com link do documento oficial (só UFs coletadas).", cobertura)


def emendas():
    resumo = carregar("emendas/resumo.json")
    arquivos = sorted(glob.glob(str(DADOS / "emendas/2026/autores/*.json"))) + \
        sorted(glob.glob(str(DADOS / "emendas/2026/coletivos/*.json")))
    if not arquivos:
        return
    coleta = (resumo or {}).get("coletadoEm") or ""
    linhas = []
    for f in arquivos:
        a = json.load(open(f, encoding="utf-8"))
        t = a.get("totais") or {}
        linhas.append([a.get("codigo") or "", limpar(a.get("nome")),
                       "coletivo" if a.get("coletivo") else "individual",
                       a.get("tipoAutor") or "", 2026, a.get("totalEmendas", ""),
                       num(t.get("indicado")), a.get("indicadoStatus") or "",
                       num(t.get("empenhado")), num(t.get("liquidado")), num(t.get("pago")),
                       num(t.get("restosInscritos")), num(t.get("restosCancelados")),
                       num(t.get("restosPagos")), coleta, GERADO_EM])
    linhas.sort(key=lambda r: (r[2], r[1]))
    gravar("emendas-2026-por-autor.csv",
           ["codigo_autor", "autor", "classe_autor", "tipo_autor", "ano", "emendas_qtd",
            "indicado", "indicado_status", "empenhado", "liquidado", "pago",
            "restos_inscritos", "restos_cancelados", "restos_pagos", "coleta_em", "gerado_em"],
           linhas,
           "Emendas parlamentares de 2026 por autor, etapas separadas (indicado não é empenhado, empenhado não é pago). "
           "Autor coletivo (bancada/comissão/relator) nunca é atribuído a um parlamentar.",
           "Brasil inteiro, arquivo em massa da CGU; indicado não verificado: o arquivo não publica a dotação por emenda; "
           f"coleta {coleta}")


def resumo_longo(nome, rel, descricao):
    r = carregar(rel)
    if not r:
        return
    coleta = r.get("coletaOriginal") or ""
    linhas = []

    def andar(secao, valor):
        if isinstance(valor, dict):
            for k, v in valor.items():
                andar(f"{secao}.{k}" if secao else k, v)
        elif isinstance(valor, list):
            for i, v in enumerate(valor):
                andar(f"{secao}[{i}]", v)
        elif isinstance(valor, (int, float)) and not isinstance(valor, bool):
            linhas.append([secao, num(valor), coleta, GERADO_EM])

    andar("", r.get("totais") or {})
    for div in r.get("divergenciasConhecidas") or []:
        linhas.append([f"divergencia_conhecida: {limpar(div if isinstance(div, str) else json.dumps(div, ensure_ascii=False))}",
                       "", coleta, GERADO_EM])
    gravar(nome, ["item", "valor", "coleta_original_em", "gerado_em"], linhas, descricao,
           f"resumo publicado da base; coleta original {coleta} (America/Campo_Grande)")


def icp():
    base = carregar("icp.json")
    if not base:
        return
    linhas = []
    for b in base.get("bases", []):
        cob = b.get("cobertura") or {}
        linhas.append([b.get("id") or "", b.get("nome") or "", b.get("orgao") or "",
                       b.get("peso", ""), "" if b.get("nota") is None else b["nota"],
                       b.get("status") or "", b.get("nivel", ""), b.get("nivelRotulo") or "",
                       cob.get("unidadesBase", ""), cob.get("unidadesConferidas", ""),
                       cob.get("divergentes", ""), b.get("dataColeta") or "",
                       b.get("dataConferencia") or "", limpar(b.get("metodoConferencia")),
                       base.get("geradoEm") or ""])
    gravar("icp-por-base.csv",
           ["base", "nome", "orgao", "peso", "nota", "status", "nivel_evidencia",
            "nivel_rotulo", "unidades_base", "unidades_conferidas", "unidades_divergentes",
            "coleta_em", "conferencia_em", "metodo_conferencia", "gerado_em"],
           linhas, "ICP por base, sem nota geral nesta versão. Base não verificada não tem nota.",
           f"{len(linhas)} bases; gerado em {base.get('geradoEm') or ''} (America/Campo_Grande)")


def indice():
    itens = "".join(
        f'<li><a href="{nome}">{nome}</a> <span class="meta">{linhas} linhas</span>'
        f'<br>{esc(desc)}<br><span class="meta">Cobertura: {esc(cob)}</span></li>'
        for nome, linhas, desc, cob in ARQUIVOS)
    corpo = f"""
<h1>Dados abertos (CSV)</h1>
<p class="nota">Os mesmos números das páginas, em arquivo para conferir e reusar.
Dados compilados em <b>CC BY 4.0</b>: pode usar, citando o Cofre Aberto Brasil e a
fonte oficial de cada base. Etapa do gasto é sempre separada, divergência fica
visível em coluna própria e ausência de dado é "não verificado" com motivo, nunca
zero. Nenhum arquivo traz CPF. Valores em reais, com ponto decimal; datas em
America/Campo_Grande. Gerados em {AGORA.strftime('%d/%m/%Y às %H:%M')} por
<code>scripts/gerar_csvs.py</code> a partir de <code>dados/</code>.</p>
<ul class="lista">{itens}</ul>
<p class="nota">Confiabilidade de cada base: <a href="../icp/">ICP por base</a>.</p>
"""
    rodape = ("Cofre Aberto Brasil — dados abertos. Fontes oficiais citadas em cada "
              "arquivo e nas páginas das bases. Divergência visível sem tolerância; "
              "ausência de dado é \"não verificado\" com motivo, nunca zero.")
    (DESTINO / "index.html").write_text(
        pagina("Dados abertos (CSV)", corpo, rodape, prefixo="../", ativo="dados"), encoding="utf-8")


def main():
    senadores(); deputados(); emendas()
    resumo_longo("presidencia-resumo.csv", "presidencia/resumo.json",
                 "Presidência da República resumida: cartão corporativo por presidente, orçamento e remuneração, como publicado.")
    resumo_longo("stf-resumo.csv", "stf/resumo.json",
                 "STF resumido: remuneração dos ministros e despesa com pessoal, como publicado.")
    icp()
    # CSVs das bases V1.1 são gerados pelos próprios geradores (antes deste
    # passo no workflow); aqui só entram no índice, sem sobrescrever.
    for nome, desc, cob in (
            ("municipios.csv",
             "Camada básica dos municípios: SICONFI (receita, despesa, pessoal, "
             "limites, saúde, educação, dívida) e prefeito eleito em 2024 (TSE).",
             "5.570 municípios; sem entrega coletada = nao_verificado com motivo"),
            ("alertas-pncp.csv",
             "Alertas PNCP de regra objetiva com regra, órgão, fornecedor, valor "
             "e fonte. Sinal de atenção, nunca acusação.",
             "cobertura PNCP parcial declarada por UF na página de alertas")):
        arq = DESTINO / nome
        if arq.exists():
            linhas = max(0, len(arq.read_text(encoding="utf-8").splitlines()) - 1)
            ARQUIVOS.append((nome, linhas, desc, cob))
    indice()
    print(f"{len(ARQUIVOS)} CSVs + site/dados/index.html gerados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
