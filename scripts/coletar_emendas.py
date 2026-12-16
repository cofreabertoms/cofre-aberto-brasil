#!/usr/bin/env python3
"""Coletor nacional de emendas parlamentares — Cofre Aberto Brasil.

Fonte oficial: Portal da Transparência (CGU), arquivo de download em massa
(público, sem chave):
  https://portaldatransparencia.gov.br/download-de-dados/emendas-parlamentares/UNICO
O ZIP traz, entre outras tabelas:
  EmendasParlamentares.csv               uma linha por emenda do ano, com
                                         empenhado/liquidado/pago/restos
  EmendasParlamentares_PorFavorecido.csv pagamentos por favorecido, por
                                         ano/mês do pagamento (corte
                                         diferente: inclui emendas de anos
                                         anteriores pagas no ano)

Adaptado do coletor do Cofre Aberto MS
(scripts/coletar_emendas_municipios.py e a coleta por API em
scripts/coletar_dados.py), tirando o filtro de MS e a lista de autores de MS:
aqui entra o Brasil inteiro, autor a autor, como a fonte publica.

Saídas (relativas à raiz do repositório):
  dados/emendas/resumo.json                    estado/cobertura p/ o ICP
  dados/emendas/<ano>/autores/<cod>-<slug>.json    autores individuais
  dados/emendas/<ano>/coletivos/<cod>-<slug>.json  bancada/comissão/relator
  dados/emendas/<ano>/favorecidos.json         quem recebeu pagamento no ano
  dados/emendas/<ano>/conferencia.json         conferência linha a linha

Regras:
  - Etapas separadas, nunca somadas: indicado / empenhado / liquidado /
    pago / restos a pagar. O arquivo em massa da CGU NÃO publica o valor
    indicado (dotação) por emenda: "indicado" entra como null com status
    "nao_verificado" e o motivo, nunca como zero nem como cópia do empenhado.
  - Bancada, comissão e relator são autores coletivos: vão para
    coletivos/, com totais próprios, e nunca são atribuídos a um
    parlamentar individual nem entram em ranking individual.
  - CPF nunca é gravado. Favorecido pessoa física (ou inscrição genérica
    sem CNPJ) entra agregado por UF/município, sem nome e sem documento.
    Só CNPJ de 14 dígitos é publicado, formatado.
  - Valores somados em Decimal (centavo exato). A conferência recompõe as
    somas a partir das linhas brutas e confronta com o que foi gravado;
    qualquer diferença vai para conferencia.json, nunca é absorvida.
    O arquivo em massa não traz total declarado pela fonte: esse confronto
    fica registrado como "nao_verificado" com o motivo.
  - Datas/horários em America/Campo_Grande.
  - Se o download falhar, sai com erro e não toca nos dados já gravados.

Uso:
  python3 scripts/coletar_emendas.py [--ano 2026]
      [--arquivo-local /tmp/EmendasParlamentares.zip]  (teste offline)
      [--confronto-json dados_anteriores.json]         (opcional: confronta
          totais por autor com outra coleta já conferida, no formato
          {"parlamentares": [{"nome", "totalEmpenhado", "totalPago"}]};
          divergência entra na conferência, visível)
      [--saida-dir dados/emendas]

Nenhuma chave de API é necessária (download público). Se um dia o confronto
for feito pela API do Portal, a chave entra só por variável de ambiente
PORTAL_TRANSPARENCIA_API_KEY no workflow, nunca no código nem no repo.
"""
import argparse
import csv
import io
import json
import re
import sys
import unicodedata
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

RAIZ = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("America/Campo_Grande")
URL = "https://portaldatransparencia.gov.br/download-de-dados/emendas-parlamentares/UNICO"
HEADERS = {"User-Agent": "CofreAbertoBrasil/1.0 (transparencia publica)"}
CSV_PRINCIPAL = "EmendasParlamentares.csv"
CSV_FAVORECIDO = "EmendasParlamentares_PorFavorecido.csv"

ETAPAS = ("empenhado", "liquidado", "pago", "restosInscritos",
          "restosCancelados", "restosPagos")
COLUNAS_ETAPA = {
    "empenhado": "Valor Empenhado",
    "liquidado": "Valor Liquidado",
    "pago": "Valor Pago",
    "restosInscritos": "Valor Restos A Pagar Inscritos",
    "restosCancelados": "Valor Restos A Pagar Cancelados",
    "restosPagos": "Valor Restos A Pagar Pagos",
}
UF_SIGLA = {
    "ACRE": "AC", "ALAGOAS": "AL", "AMAPÁ": "AP", "AMAZONAS": "AM",
    "BAHIA": "BA", "CEARÁ": "CE", "DISTRITO FEDERAL": "DF",
    "ESPÍRITO SANTO": "ES", "GOIÁS": "GO", "MARANHÃO": "MA",
    "MATO GROSSO": "MT", "MATO GROSSO DO SUL": "MS", "MINAS GERAIS": "MG",
    "PARANÁ": "PR", "PARAÍBA": "PB", "PARÁ": "PA", "PERNAMBUCO": "PE",
    "PIAUÍ": "PI", "RIO DE JANEIRO": "RJ", "RIO GRANDE DO NORTE": "RN",
    "RIO GRANDE DO SUL": "RS", "RONDÔNIA": "RO", "RORAIMA": "RR",
    "SANTA CATARINA": "SC", "SERGIPE": "SE", "SÃO PAULO": "SP",
    "TOCANTINS": "TO",
}
_CPF = re.compile(r"\s*(?:\*\*\*\.\d{3}\.\d{3}-\*\*|\d{3}\.\d{3}\.\d{3}-\d{2})")
# Nome reservado do projeto: nunca aparece em arquivo do repo, nem como
# parte do nome de um favorecido (nesse caso o nome é omitido e ficam
# CNPJ, UF/município e valores). Montado por concatenação.
_NOME_RESERVADO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)


def agora_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def log(msg):
    print(f"[{datetime.now(TZ).strftime('%H:%M:%S')}] {msg}", flush=True)


def norm(t):
    t = unicodedata.normalize("NFD", str(t or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", t).strip()


def slug(t):
    s = unicodedata.normalize("NFD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "sem-nome"


def titulo(t):
    out = []
    for i, p in enumerate(str(t or "").lower().split()):
        out.append(p if i and p in ("de", "da", "do", "das", "dos", "e") else p[:1].upper() + p[1:])
    return " ".join(out)


def parse_valor(txt):
    """Valor da CGU: '1.234.567,89'; estorno negativo vem '- 2.664,31'."""
    s = re.sub(r"\s+", "", str(txt or ""))
    if not s:
        return Decimal("0")
    try:
        return Decimal(s.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return Decimal("0")


def dinheiro(d):
    """Decimal -> número JSON com centavo exato (soma sempre em Decimal)."""
    return float(d.quantize(Decimal("0.01")))


def classificar_tipo(tipo_fonte):
    """(classe, coletivo) a partir do 'Tipo de Emenda' da fonte."""
    t = norm(tipo_fonte)
    if "BANCADA" in t:
        return "bancada", True
    if "COMISS" in t:
        return "comissao", True
    if "RELATOR" in t:
        return "relator", True
    if "ESPECIAIS" in t:
        return "individual_especial_pix", False
    if "INDIVIDUAL" in t:
        return "individual_definida", False
    return "outro", False


def cnpj_publico(txt):
    n = "".join(ch for ch in str(txt or "") if ch.isdigit())
    if len(n) == 14 and not n.startswith("000"):
        return f"{n[:2]}.{n[2:5]}.{n[5:8]}/{n[8:12]}-{n[12:]}"
    return None


def limpar_nome(nome):
    return _CPF.sub("", nome or "").strip(" -")


def nome_favorecido_publicavel(nome):
    """(nome, rotulo): nome omitido se contiver o nome reservado do projeto."""
    nome = limpar_nome(re.sub(r"\s+", " ", nome or "").strip())
    if _NOME_RESERVADO.search(nome):
        return None, ("Nome omitido nesta base (regra do projeto); "
                      "CNPJ, destino e valores mantidos")
    return nome, None


def baixar(destino):
    """Baixa o ZIP oficial em streaming; devolve (url, last_modified)."""
    ultimo = None
    for tentativa in range(1, 4):
        try:
            log(f"Baixando emendas (CGU): {URL} (tentativa {tentativa}/3)")
            with requests.get(URL, headers=HEADERS, timeout=600, stream=True) as r:
                r.raise_for_status()
                with open(destino, "wb") as f:
                    for bloco in r.iter_content(1 << 20):
                        f.write(bloco)
                modificado = r.headers.get("Last-Modified")
            log(f"Download ok: {destino} ({destino.stat().st_size} bytes, "
                f"Last-Modified: {modificado})")
            return URL, modificado
        except Exception as e:
            ultimo = e
            log(f"  tentativa {tentativa} falhou: {e}")
    raise RuntimeError(f"download da CGU falhou após 3 tentativas: {ultimo}")


def ler_csv(z, nome):
    with z.open(nome) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="latin-1", newline=""),
                                  delimiter=";")


def coletar(z, ano):
    """Lê as duas tabelas do ZIP e devolve as estruturas agregadas + brutos."""
    autores = {}          # (codigo, coletivo) -> agregado
    soma_bruta = {e: Decimal(0) for e in ETAPAS}
    soma_bruta_classe = defaultdict(lambda: {e: Decimal(0) for e in ETAPAS})
    codigos_emenda = Counter()
    linhas = 0
    observacoes = Counter()
    exemplos_obs = defaultdict(list)

    for r in ler_csv(z, CSV_PRINCIPAL):
        if (r.get("Ano da Emenda") or "").strip() != str(ano):
            continue
        linhas += 1
        codigo = (r.get("Código do Autor da Emenda") or "").strip() or "S/I"
        nome = (r.get("Nome do Autor da Emenda") or "").strip()
        tipo_fonte = (r.get("Tipo de Emenda") or "").strip()
        classe, coletivo = classificar_tipo(tipo_fonte)
        valores = {e: parse_valor(r.get(COLUNAS_ETAPA[e])) for e in ETAPAS}
        cod_emenda = (r.get("Código da Emenda") or "").strip()
        codigos_emenda[cod_emenda] += 1
        for e in ETAPAS:
            soma_bruta[e] += valores[e]
            soma_bruta_classe[classe][e] += valores[e]
        if valores["pago"] > valores["empenhado"]:
            observacoes["pago_maior_que_empenhado"] += 1
            if len(exemplos_obs["pago_maior_que_empenhado"]) < 10:
                exemplos_obs["pago_maior_que_empenhado"].append(
                    {"codigoEmenda": cod_emenda, "autor": titulo(nome),
                     "empenhado": dinheiro(valores["empenhado"]),
                     "pago": dinheiro(valores["pago"])})
        if valores["liquidado"] > valores["empenhado"]:
            observacoes["liquidado_maior_que_empenhado"] += 1
            if len(exemplos_obs["liquidado_maior_que_empenhado"]) < 10:
                exemplos_obs["liquidado_maior_que_empenhado"].append(
                    {"codigoEmenda": cod_emenda, "autor": titulo(nome),
                     "empenhado": dinheiro(valores["empenhado"]),
                     "liquidado": dinheiro(valores["liquidado"])})

        uf_nome = (r.get("UF") or "").strip()
        municipio = (r.get("Município") or "").strip()
        ibge = (r.get("Código Município IBGE") or "").strip()
        emenda = {
            "codigoEmenda": cod_emenda,
            "numero": (r.get("Número da emenda") or "").strip() or None,
            "tipo": classe,
            "tipoFonte": tipo_fonte,
            "localidade": (r.get("Localidade de aplicação do recurso") or "").strip() or None,
            "uf": UF_SIGLA.get(uf_nome.upper()),
            "ufNomeFonte": uf_nome or None,
            "municipio": None if norm(municipio) in ("", "SEM INFORMACAO") else titulo(municipio),
            "municipioIbge": ibge if ibge.isdigit() else None,
            "funcao": (r.get("Nome Função") or "").strip() or None,
            "subfuncao": (r.get("Nome Subfunção") or "").strip() or None,
            "indicado": None,
            **{e: dinheiro(valores[e]) for e in ETAPAS},
        }
        chave = (codigo, coletivo)
        a = autores.setdefault(chave, {
            "codigo": codigo, "nomeFonte": nome, "coletivo": coletivo,
            "classes": Counter(), "emendas": [],
            "totais": {e: Decimal(0) for e in ETAPAS},
            "porTipo": defaultdict(lambda: {e: Decimal(0) for e in ETAPAS}),
            "porUfDestino": defaultdict(lambda: {e: Decimal(0) for e in ETAPAS}),
        })
        a["classes"][classe] += 1
        a["emendas"].append(emenda)
        for e in ETAPAS:
            a["totais"][e] += valores[e]
            a["porTipo"][classe][e] += valores[e]
            a["porUfDestino"][emenda["uf"] or "sem_uf_na_fonte"][e] += valores[e]

    # --- Corte por favorecido: pagamentos feitos no ano (inclui emendas de
    # anos anteriores). Nunca somar com o "pago" das emendas do ano.
    favorecidos = {}
    fav_por_autor = defaultdict(dict)   # codigo autor -> chave favorecido -> agregado
    fav_soma_bruta = Decimal(0)
    fav_linhas = 0
    fav_meses = Counter()
    fav_autores = set()
    fav_tipos = Counter()
    for r in ler_csv(z, CSV_FAVORECIDO):
        anomes = (r.get("Ano/Mês") or "").strip()
        if not anomes.startswith(str(ano)):
            continue
        v = parse_valor(r.get("Valor Recebido"))
        fav_linhas += 1
        fav_meses[anomes] += 1
        fav_soma_bruta += v
        classe, coletivo = classificar_tipo(r.get("Tipo de Emenda"))
        fav_tipos[classe] += 1
        cod_autor = (r.get("Código do Autor da Emenda") or "").strip() or "S/I"
        nome_autor = (r.get("Nome do Autor da Emenda") or "").strip()
        fav_autores.add(cod_autor)
        cnpj = cnpj_publico(r.get("Código do Favorecido"))
        tipo_fav = (r.get("Tipo Favorecido") or "").strip()
        uf = (r.get("UF Favorecido") or "").strip().upper()
        uf = uf if re.fullmatch(r"[A-Z]{2}", uf) else None
        municipio = (r.get("Município Favorecido") or "").strip()
        municipio = None if norm(municipio) in ("", "SEM INFORMACAO") else titulo(municipio)
        if cnpj:
            chave_fav = ("cnpj", cnpj)
            nome_fav, rotulo = nome_favorecido_publicavel(r.get("Favorecido"))
        elif tipo_fav == "Unidade Gestora":
            nome_bruto = limpar_nome(re.sub(r"\s+", " ", r.get("Favorecido") or "").strip())
            nome_fav, rotulo = nome_favorecido_publicavel(nome_bruto)
            chave_fav = ("ug", norm(nome_bruto), uf, municipio)
        else:
            # Pessoa física / inscrição genérica / sem informação: sem nome,
            # sem documento; agregado por tipo + UF + município.
            nome_fav = None
            rotulo = {
                "Pessoa Fisica": "Pessoas físicas (nomes não publicados nesta base)",
                "Sem informação": "Favorecido sem informação na fonte",
            }.get(tipo_fav, "Inscrição genérica (nome não publicado nesta base)")
            chave_fav = ("agregado", rotulo, uf, municipio)
        f = favorecidos.setdefault(chave_fav, {
            "nome": nome_fav, "rotulo": rotulo, "cnpj": cnpj,
            "tipoFavorecidoFonte": tipo_fav or None,
            "naturezaJuridica": (r.get("Natureza Jurídica") or "").strip() or None,
            "uf": uf, "municipio": municipio,
            "valorRecebidoNoAno": Decimal(0), "pagamentos": 0, "autores": {},
        })
        f["valorRecebidoNoAno"] += v
        f["pagamentos"] += 1
        fa = f["autores"].setdefault(cod_autor, {
            "codigo": cod_autor, "nome": titulo(nome_autor),
            "coletivo": coletivo, "valor": Decimal(0), "pagamentos": 0})
        fa["valor"] += v
        fa["pagamentos"] += 1
        pa = fav_por_autor[cod_autor].setdefault(chave_fav, {
            "nome": nome_fav, "rotulo": rotulo, "cnpj": cnpj, "uf": uf,
            "municipio": municipio, "valor": Decimal(0), "pagamentos": 0})
        pa["valor"] += v
        pa["pagamentos"] += 1

    return {
        "autores": autores, "soma_bruta": soma_bruta,
        "soma_bruta_classe": soma_bruta_classe, "linhas": linhas,
        "codigos_emenda": codigos_emenda, "observacoes": observacoes,
        "exemplos_obs": exemplos_obs,
        "favorecidos": favorecidos, "fav_por_autor": fav_por_autor,
        "fav_soma_bruta": fav_soma_bruta, "fav_linhas": fav_linhas,
        "fav_meses": fav_meses, "fav_autores": fav_autores,
        "fav_tipos": fav_tipos,
    }


def totais_json(totais):
    return {"indicado": None, **{e: dinheiro(totais[e]) for e in ETAPAS}}


def gravar(dados, ano, saida, meta, confronto=None):
    dir_ano = saida / str(ano)
    dir_autores, dir_coletivos = dir_ano / "autores", dir_ano / "coletivos"
    for d in (dir_autores, dir_coletivos):
        d.mkdir(parents=True, exist_ok=True)
        for velho in d.glob("*.json"):
            velho.unlink()

    individuais, coletivos = [], []
    soma_gravada = {e: Decimal(0) for e in ETAPAS}
    for (codigo, coletivo), a in sorted(dados["autores"].items()):
        nome = titulo(a["nomeFonte"])
        favs = sorted(dados["fav_por_autor"].get(codigo, {}).values(),
                      key=lambda x: -x["valor"])
        total_recebido = sum((x["valor"] for x in favs), Decimal(0))
        registro = {
            "codigo": codigo,
            "nome": nome,
            "nomeFonte": a["nomeFonte"],
            "coletivo": coletivo,
            "tipoAutor": ("coletivo" if coletivo else "individual"),
            "classesDeEmenda": dict(a["classes"]),
            "ano": ano,
            "totalEmendas": len(a["emendas"]),
            "totais": totais_json(a["totais"]),
            "indicadoStatus": "nao_verificado",
            "indicadoMotivo": meta["indicadoMotivo"],
            "porTipo": {k: totais_json(v) for k, v in sorted(a["porTipo"].items())},
            "porUfDestino": {k: totais_json(v)
                             for k, v in sorted(a["porUfDestino"].items())},
            "emendas": sorted(a["emendas"], key=lambda e: -e["pago"]),
            "favorecidosPagamentosNoAno": {
                "corte": (f"pagamentos feitos em {ano} (inclui emendas de anos "
                          "anteriores); não somar com o pago das emendas do ano"),
                "totalRecebidoNoAno": dinheiro(total_recebido),
                "favorecidosDistintos": len(favs),
                "mostrando": min(20, len(favs)),
                "maiores": [{
                    "nome": x["nome"], "rotulo": x["rotulo"], "cnpj": x["cnpj"],
                    "uf": x["uf"], "municipio": x["municipio"],
                    "valorRecebidoNoAno": dinheiro(x["valor"]),
                    "pagamentos": x["pagamentos"],
                } for x in favs[:20]],
            },
            "fonte": meta["fonte"],
            "coletadoEm": meta["coletadoEm"],
        }
        destino = (dir_coletivos if coletivo else dir_autores) / \
            f"{codigo}-{slug(nome)}.json"
        destino.write_text(json.dumps(registro, ensure_ascii=False),
                           encoding="utf-8")
        for e in ETAPAS:
            soma_gravada[e] += a["totais"][e]
        resumo_autor = {"codigo": codigo, "nome": nome, "coletivo": coletivo,
                        "totalEmendas": len(a["emendas"]),
                        "totais": totais_json(a["totais"]),
                        "arquivo": str(destino.relative_to(saida.parent.parent))
                        if destino.is_relative_to(saida.parent.parent)
                        else destino.name}
        (coletivos if coletivo else individuais).append(resumo_autor)

    individuais.sort(key=lambda x: -x["totais"]["pago"])
    coletivos.sort(key=lambda x: -x["totais"]["pago"])

    lista_fav = []
    for f in dados["favorecidos"].values():
        lista_fav.append({
            "nome": f["nome"], "rotulo": f["rotulo"], "cnpj": f["cnpj"],
            "tipoFavorecidoFonte": f["tipoFavorecidoFonte"],
            "naturezaJuridica": f["naturezaJuridica"],
            "uf": f["uf"], "municipio": f["municipio"],
            "valorRecebidoNoAno": dinheiro(f["valorRecebidoNoAno"]),
            "pagamentos": f["pagamentos"],
            "autores": sorted(
                ({"codigo": x["codigo"], "nome": x["nome"],
                  "coletivo": x["coletivo"], "valor": dinheiro(x["valor"]),
                  "pagamentos": x["pagamentos"]} for x in f["autores"].values()),
                key=lambda x: -x["valor"]),
        })
    lista_fav.sort(key=lambda x: -x["valorRecebidoNoAno"])
    (dir_ano / "favorecidos.json").write_text(json.dumps({
        "ano": ano,
        "corte": (f"pagamentos de emendas feitos em {ano}, por favorecido; "
                  "inclui emendas de anos anteriores pagas no ano e autores "
                  "que não têm emenda nova no ano. Não somar com o pago das "
                  "emendas do ano: são cortes diferentes da mesma fonte."),
        "totalRecebidoNoAno": dinheiro(dados["fav_soma_bruta"]),
        "pagamentos": dados["fav_linhas"],
        "favorecidosDistintos": len(lista_fav),
        "autoresDistintos": len(dados["fav_autores"]),
        "meses": {f"{m[4:]}/{m[:4]}": n for m, n in sorted(dados["fav_meses"].items())},
        "favorecidos": lista_fav,
        "fonte": meta["fonte"], "coletadoEm": meta["coletadoEm"],
    }, ensure_ascii=False), encoding="utf-8")

    # ---------------- conferência ----------------
    divergencias = []
    for e in ETAPAS:
        dif = soma_gravada[e] - dados["soma_bruta"][e]
        if dif != 0:
            divergencias.append({"tipo": "soma_gravada_diverge_da_soma_bruta",
                                 "etapa": e, "diferenca": str(dif)})
    duplicados = {c: n for c, n in dados["codigos_emenda"].items() if n > 1}
    if duplicados:
        divergencias.append({"tipo": "problema_na_fonte_codigo_emenda_duplicado",
                             "quantidade": len(duplicados),
                             "exemplos": dict(list(duplicados.items())[:10])})
    soma_fav_gravada = sum((Decimal(str(x["valorRecebidoNoAno"]))
                            for x in lista_fav), Decimal(0))
    if soma_fav_gravada != dados["fav_soma_bruta"]:
        divergencias.append({
            "tipo": "soma_favorecidos_diverge_da_soma_bruta",
            "diferenca": str(soma_fav_gravada - dados["fav_soma_bruta"])})

    confronto_resumo = None
    if confronto:
        por_nome = {norm(x["nome"]): x for x in individuais + coletivos}
        conferidos, divergentes, ausentes = 0, [], []
        for p in confronto.get("parlamentares", []):
            nosso = por_nome.get(norm(p.get("nome")))
            if not nosso:
                ausentes.append(p.get("nome"))
                continue
            conferidos += 1
            for campo, etapa in (("totalEmpenhado", "empenhado"),
                                 ("totalPago", "pago")):
                esperado = Decimal(str(p.get(campo, "0"))).quantize(Decimal("0.01"))
                nosso_v = Decimal(str(nosso["totais"][etapa])).quantize(Decimal("0.01"))
                if esperado != nosso_v:
                    divergentes.append({"autor": p.get("nome"), "etapa": etapa,
                                        "confronto": str(esperado),
                                        "coletado": str(nosso_v),
                                        "diferenca": str(nosso_v - esperado)})
        confronto_resumo = {
            "descricao": ("totais por autor confrontados com coleta anterior "
                          "já conferida (arquivo informado em --confronto-json)"),
            "autoresConferidos": conferidos,
            "autoresAusentesNaColeta": ausentes,
            "divergencias": divergentes,
        }
        divergencias.extend({"tipo": "confronto_com_coleta_anterior", **d}
                            for d in divergentes)

    conferencia = {
        "ano": ano, "coletadoEm": meta["coletadoEm"], "fonte": meta["fonte"],
        "metodo": ("recomputação linha a linha do arquivo oficial: soma bruta "
                   "das linhas do ano confrontada com a soma do que foi "
                   "gravado por autor, etapa a etapa, sem tolerância "
                   "(centavo conta)"),
        "linhasEmendasDoAno": dados["linhas"],
        "codigosDeEmendaDistintos": len(dados["codigos_emenda"]),
        "somaBrutaFonte": {e: str(dados["soma_bruta"][e]) for e in ETAPAS},
        "somaGravadaPorAutor": {e: str(soma_gravada[e]) for e in ETAPAS},
        "diferencas": {e: str(soma_gravada[e] - dados["soma_bruta"][e])
                       for e in ETAPAS},
        "totalDeclaradoPelaFonte": None,
        "totalDeclaradoStatus": "nao_verificado",
        "totalDeclaradoMotivo": ("o arquivo de download em massa da CGU não "
                                 "traz total declarado para confrontar; a "
                                 "conferência é a recomputação linha a linha"),
        "favorecidos": {
            "linhasPagamentosNoAno": dados["fav_linhas"],
            "somaBrutaFonte": str(dados["fav_soma_bruta"]),
            "somaGravada": str(soma_fav_gravada),
            "diferenca": str(soma_fav_gravada - dados["fav_soma_bruta"]),
        },
        "observacoes": dict(dados["observacoes"]),
        "exemplosObservacoes": {k: v for k, v in dados["exemplos_obs"].items()},
        "confrontoComColetaAnterior": confronto_resumo,
        "divergencias": divergencias,
    }
    (dir_ano / "conferencia.json").write_text(
        json.dumps(conferencia, ensure_ascii=False, indent=1), encoding="utf-8")

    def soma_grupo(grupo):
        t = {e: Decimal(0) for e in ETAPAS}
        for x in grupo:
            for e in ETAPAS:
                t[e] += Decimal(str(x["totais"][e]))
        return totais_json(t)

    por_uf = defaultdict(lambda: {e: Decimal(0) for e in ETAPAS})
    for a in dados["autores"].values():
        for uf, v in a["porUfDestino"].items():
            for e in ETAPAS:
                por_uf[uf][e] += v[e]

    resumo = {
        "base": "emendas_parlamentares",
        "ano": ano,
        "estado": "nacional_coletada",
        "cobertura": (f"Brasil inteiro, emendas de {ano} como publicadas no "
                      "arquivo em massa da CGU; autores individuais e "
                      "coletivos (bancada/comissão/relator) separados"),
        "fonte": meta["fonte"],
        "fonteUrl": URL,
        "arquivoFonteModificadoEm": meta.get("arquivoModificadoEm"),
        "coletadoEm": meta["coletadoEm"],
        "fuso": "America/Campo_Grande",
        "etapas": {
            "descricao": ("etapas do gasto separadas, nunca somadas entre si; "
                          "indicado não é publicado no arquivo em massa"),
            "indicado": None,
            "indicadoStatus": "nao_verificado",
            "indicadoMotivo": meta["indicadoMotivo"],
            "geral": totais_json(dados["soma_bruta"]),
            "autoresIndividuais": soma_grupo(individuais),
            "autoresColetivos": soma_grupo(coletivos),
            "porTipo": {k: totais_json(v) for k, v in
                        sorted(dados["soma_bruta_classe"].items())},
        },
        "contagens": {
            "emendasDoAno": dados["linhas"],
            "autoresIndividuais": len(individuais),
            "autoresColetivos": len(coletivos),
            "pagamentosFavorecidosNoAno": dados["fav_linhas"],
            "favorecidosDistintos": len(lista_fav),
        },
        "porUfDestino": {k: totais_json(v) for k, v in sorted(por_uf.items())},
        "maioresAutoresIndividuaisPorPago": individuais[:20],
        "autoresColetivos": coletivos,
        "favorecidosPagamentosNoAno": {
            "corte": (f"pagamentos feitos em {ano} (inclui emendas de anos "
                      "anteriores); não somar com o pago das emendas do ano"),
            "totalRecebidoNoAno": dinheiro(dados["fav_soma_bruta"]),
            "maiores": [{k: x[k] for k in ("nome", "rotulo", "cnpj", "uf",
                                           "municipio", "valorRecebidoNoAno",
                                           "pagamentos")}
                        for x in lista_fav[:20]],
            "arquivo": f"dados/emendas/{ano}/favorecidos.json",
        },
        "conferencia": {
            "arquivo": f"dados/emendas/{ano}/conferencia.json",
            "divergencias": len(divergencias),
            "totalDeclaradoPelaFonteStatus": "nao_verificado",
        },
        "naoVerificado": [
            {"item": "valor indicado (dotação) por emenda",
             "motivo": meta["indicadoMotivo"]},
            {"item": "total declarado pela fonte",
             "motivo": conferencia["totalDeclaradoMotivo"]},
        ],
    }
    (saida / "resumo.json").write_text(
        json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
    return resumo, conferencia


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ano", type=int, default=datetime.now(TZ).year)
    ap.add_argument("--arquivo-local", help="ZIP já baixado (teste offline)")
    ap.add_argument("--fonte-modificado-em",
                    help="Last-Modified do arquivo oficial, quando o ZIP "
                         "local veio do download oficial (proveniência)")
    ap.add_argument("--confronto-json",
                    help="coleta anterior conferida p/ confrontar por autor")
    ap.add_argument("--saida-dir", default=str(RAIZ / "dados" / "emendas"))
    args = ap.parse_args()

    modificado = args.fonte_modificado_em
    if args.arquivo_local:
        caminho = Path(args.arquivo_local)
        if not caminho.exists():
            print(f"ERRO: arquivo local não existe: {caminho}", file=sys.stderr)
            return 1
    else:
        caminho = Path(f"/tmp/EmendasParlamentares-{args.ano}.zip")
        try:
            _, modificado = baixar(caminho)
        except Exception as e:
            print(f"ERRO: {e} — dados anteriores mantidos", file=sys.stderr)
            return 1

    try:
        z = zipfile.ZipFile(caminho)
        faltando = [n for n in (CSV_PRINCIPAL, CSV_FAVORECIDO)
                    if n not in z.namelist()]
        if faltando:
            print(f"ERRO: ZIP sem as tabelas esperadas: {faltando} "
                  f"(tem: {z.namelist()}) — dados anteriores mantidos",
                  file=sys.stderr)
            return 1
        dados = coletar(z, args.ano)
    except Exception as e:
        print(f"ERRO lendo a fonte: {e} — dados anteriores mantidos",
              file=sys.stderr)
        return 1
    if not dados["linhas"]:
        print(f"ERRO: nenhuma emenda de {args.ano} na fonte — dados "
              "anteriores mantidos", file=sys.stderr)
        return 1

    confronto = None
    if args.confronto_json:
        confronto = json.load(open(args.confronto_json, encoding="utf-8"))

    meta = {
        "fonte": ("Portal da Transparência (CGU), download em massa de "
                  "emendas parlamentares"),
        "arquivoModificadoEm": modificado,
        "coletadoEm": agora_iso(),
        "indicadoMotivo": ("o arquivo de download em massa da CGU publica "
                           "empenhado/liquidado/pago/restos, mas não o valor "
                           "indicado (dotação) por emenda"),
    }
    resumo, conferencia = gravar(dados, args.ano, Path(args.saida_dir),
                                 meta, confronto)
    g = resumo["etapas"]["geral"]
    log(f"Emendas {args.ano}: {resumo['contagens']['emendasDoAno']} emendas, "
        f"{resumo['contagens']['autoresIndividuais']} autores individuais + "
        f"{resumo['contagens']['autoresColetivos']} coletivos")
    log(f"  empenhado R$ {g['empenhado']:,.2f} | liquidado R$ "
        f"{g['liquidado']:,.2f} | pago R$ {g['pago']:,.2f} "
        "(etapas separadas, não somar)")
    log(f"  favorecidos (pagamentos em {args.ano}): "
        f"{resumo['contagens']['pagamentosFavorecidosNoAno']} pagamentos, "
        f"R$ {resumo['favorecidosPagamentosNoAno']['totalRecebidoNoAno']:,.2f}")
    log(f"  divergências na conferência: {len(conferencia['divergencias'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
