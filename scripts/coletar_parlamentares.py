#!/usr/bin/env python3
"""Cofre Aberto Brasil — bases complementares por parlamentar.

Gera, em dados/parlamentares/:
- patrimonio.json      patrimônio declarado ao TSE (bem_candidato +
                       consulta_cand 2018/2022), só total e nº de bens
- senado-historico.json CEAPS 2023-2025 agregada por senador/ano/categoria/mês
- equipe-senado.json   servidores por gabinete de senador, agregado
                       por vínculo/função/cargo/categoria (sem nomes)
- emendas-autor.json   mapa código CGU -> deputado/senador atual
- referencias.json     subsídio/auxílio-moradia/verba de gabinete (referência)

Regras de privacidade (inegociáveis):
- CPF, título de eleitor, e-mail, nascimento e descrição de bem NUNCA são
  gravados. Na leitura do TSE só as colunas da lista branca abaixo são
  extraídas da linha; as demais são descartadas sem retenção.
- Nome de servidor nunca é gravado: a equipe sai só agregada.
- Nota CEAPS individual (fornecedor/documento) nunca é gravada: só somas.
- O cache bruto fica fora do repositório (padrão /tmp); o coletor recusa
  cache dentro do repo para o bruto nunca ser versionado por engano.

Casamento (patrimônio e emendas): nome normalizado (sem acento/caixa/
pontuação) exato + UF (patrimônio), contra nome de urna, nome civil e nome
social (TSE). Só casamento único; ambíguo é descartado e contado, sem
casamento é listado como não verificado, nunca forçado.

Uso:
    python3 scripts/coletar_parlamentares.py [--atualizar]
        [--apenas patrimonio,senado-historico,equipe-senado,emendas,referencias]
        [--cache-dir /tmp/cofre-parlamentares-cache]
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import unicodedata
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
SAIDA = ROOT / "dados" / "parlamentares"
FUSO = ZoneInfo("America/Campo_Grande")
HEADERS = {"User-Agent": "CofreAbertoBrasil/1.0 (transparencia publica)"}

TSE_BASE = "https://cdn.tse.jus.br/estatistica/sead/odsele"
CEAPS_URL = "https://adm.senado.gov.br/adm-dadosabertos/api/v1/senadores/despesas_ceaps/{ano}"
SERVIDORES_URL = "https://adm.senado.gov.br/adm-dadosabertos/api/v1/servidores?formato=json"
UFS = "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()

# Lista branca de colunas do TSE: qualquer outra coluna (CPF, título, e-mail,
# nascimento, descrição do bem...) é descartada na leitura, sem retenção.
COLS_CONSULTA = ("SG_UF", "DS_CARGO", "SQ_CANDIDATO",
                 "NM_CANDIDATO", "NM_URNA_CANDIDATO", "NM_SOCIAL_CANDIDATO")
COLS_BEM = ("SG_UF", "SQ_CANDIDATO", "VR_BEM_CANDIDATO")

CPF_RE = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
NAO_INFORMADO = "Não informado na fonte"
RESSALVA_REF = "valor de referência, não gasto individual; confirmar na Casa"


def agora():
    return datetime.now(timezone.utc).astimezone(FUSO).isoformat(timespec="seconds")


def log(msg):
    print(msg, flush=True)


def normalizar(nome):
    """Sem acento, caixa alta, sem pontuação, espaços colapsados."""
    s = unicodedata.normalize("NFKD", nome or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^A-Z0-9 ]", " ", s.upper())
    return re.sub(r"\s+", " ", s).strip()


def dinheiro(valor):
    """Decimal -> float com 2 casas (JSON)."""
    return float(Decimal(valor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def gravar(nome, dados):
    """Grava JSON com trava anti-CPF e escrita atômica."""
    texto = json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=False)
    if CPF_RE.search(texto):
        raise SystemExit(f"ABORTADO: padrão de CPF detectado em {nome}; nada gravado")
    SAIDA.mkdir(parents=True, exist_ok=True)
    tmp = SAIDA / (nome + ".tmp")
    tmp.write_text(texto + "\n", encoding="utf-8")
    tmp.replace(SAIDA / nome)
    log(f"  {nome}: {(SAIDA / nome).stat().st_size / 1024:.0f} KB")


class Cache:
    """Cache bruto fora do repo (contém a fonte como veio; nunca versionar)."""

    def __init__(self, diretorio, atualizar=False):
        self.dir = Path(diretorio)
        if ROOT in self.dir.resolve().parents or self.dir.resolve() == ROOT:
            raise SystemExit("cache-dir dentro do repositório é recusado "
                             "(o bruto contém dados pessoais da fonte)")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.atualizar = atualizar

    def baixar(self, url, nome_arquivo, timeout=180):
        destino = self.dir / nome_arquivo
        if destino.exists() and destino.stat().st_size > 0 and not self.atualizar:
            log(f"  cache: {nome_arquivo} ({destino.stat().st_size / 1e6:.1f} MB)")
            return destino
        log(f"  baixando {url}")
        with requests.get(url, headers=HEADERS, timeout=timeout, stream=True) as r:
            r.raise_for_status()
            tmp = destino.with_suffix(destino.suffix + ".part")
            with open(tmp, "wb") as fh:
                for bloco in r.iter_content(1 << 20):
                    fh.write(bloco)
            tmp.replace(destino)
        os.chmod(destino, 0o600)
        log(f"    {destino.stat().st_size / 1e6:.1f} MB")
        return destino

    def baixar_json(self, url, nome_arquivo):
        caminho = self.baixar(url, nome_arquivo)
        return json.loads(caminho.read_text(encoding="utf-8"))


def carregar_listas():
    deps = json.loads((ROOT / "dados/deputados.json").read_text(encoding="utf-8"))["deputados"]
    sens = json.loads((ROOT / "dados/senado/senadores.json").read_text(encoding="utf-8"))["senadores"]
    return deps, sens


# ---------------------------------------------------------------- patrimônio
def indice_candidatos(cache, ano, cargo):
    """{(UF, nome normalizado): {SQ_CANDIDATO}} para um cargo/ano do TSE."""
    url = f"{TSE_BASE}/consulta_cand/consulta_cand_{ano}.zip"
    caminho = cache.baixar(url, f"consulta_cand_{ano}.zip")
    indice = defaultdict(set)
    total = 0
    with zipfile.ZipFile(caminho) as z:
        nomes = set(z.namelist())
        for uf in UFS:
            membro = f"consulta_cand_{ano}_{uf}.csv"
            if membro not in nomes:
                raise SystemExit(f"{membro} ausente em consulta_cand_{ano}.zip")
            with z.open(membro) as fh:
                leitor = csv.reader(io.TextIOWrapper(fh, encoding="latin-1", newline=""),
                                    delimiter=";")
                cabecalho = next(leitor)
                ix = {c: cabecalho.index(c) for c in COLS_CONSULTA}
                for linha in leitor:
                    if normalizar(linha[ix["DS_CARGO"]]) != cargo:
                        continue
                    sq = linha[ix["SQ_CANDIDATO"]]
                    uf_cand = linha[ix["SG_UF"]]
                    nomes_cand = {normalizar(linha[ix[c]]) for c in
                                  ("NM_CANDIDATO", "NM_URNA_CANDIDATO", "NM_SOCIAL_CANDIDATO")}
                    nomes_cand.discard("")
                    nomes_cand.discard("NE")  # #NE# = não informado na fonte
                    for n in nomes_cand:
                        if sq not in indice[(uf_cand, n)]:
                            indice[(uf_cand, n)].add(sq)
                    total += 1
    return indice, total, url


def somar_bens(cache, ano, sqs_procurados):
    """{SQ: (total Decimal, nº de bens)} só para os SQ casados.

    Descrição/tipo do bem não são lidos nem retidos (lista branca)."""
    url = f"{TSE_BASE}/bem_candidato/bem_candidato_{ano}.zip"
    caminho = cache.baixar(url, f"bem_candidato_{ano}.zip")
    soma = {sq: [Decimal("0"), 0] for sq in sqs_procurados}
    if not sqs_procurados:
        return soma, url
    with zipfile.ZipFile(caminho) as z:
        nomes = set(z.namelist())
        for uf in UFS:
            membro = f"bem_candidato_{ano}_{uf}.csv"
            if membro not in nomes:
                continue
            with z.open(membro) as fh:
                leitor = csv.reader(io.TextIOWrapper(fh, encoding="latin-1", newline=""),
                                    delimiter=";")
                cabecalho = next(leitor)
                ix = {c: cabecalho.index(c) for c in COLS_BEM}
                for linha in leitor:
                    sq = linha[ix["SQ_CANDIDATO"]]
                    if sq in soma:
                        bruto = (linha[ix["VR_BEM_CANDIDATO"]] or "0").strip()
                        soma[sq][0] += Decimal(bruto.replace(".", "").replace(",", ".")
                                                if "," in bruto else bruto)
                        soma[sq][1] += 1
    return soma, url


def casar(pessoa, indice):
    """Retorna ('unico', sq) | ('ambiguo', n) | ('nenhum', 0)."""
    sqs = indice.get((pessoa["uf"], normalizar(pessoa["nome"])), set())
    if len(sqs) == 1:
        return "unico", next(iter(sqs))
    if len(sqs) > 1:
        return "ambiguo", len(sqs)
    return "nenhum", 0


def coletar_patrimonio(cache, deps, sens, coletado_em):
    log("patrimônio TSE (consulta_cand + bem_candidato 2018/2022)")
    idx_dep, cand_dep, url_consulta_2022 = indice_candidatos(cache, 2022, "DEPUTADO FEDERAL")
    idx_sen22, cand_sen22, _ = indice_candidatos(cache, 2022, "SENADOR")
    idx_sen18, cand_sen18, url_consulta_2018 = indice_candidatos(cache, 2018, "SENADOR")
    log(f"  candidaturas na fonte: dep.federal 2022={cand_dep} "
        f"senador 2022={cand_sen22} senador 2018={cand_sen18}")

    # casa -> {id: (pessoa, ano, cargo, sq)}; ambíguos/sem casamento à parte
    casados = {"deputado": {}, "senador": {}}
    nao_casados = {"deputados": [], "senadores": []}
    contagem = {"deputados": Counter(), "senadores": Counter()}

    for dep in deps:
        tipo, valor = casar(dep, idx_dep)
        if tipo == "unico":
            casados["deputado"][dep["id"]] = (dep, 2022, "Deputado federal", valor)
            contagem["deputados"]["casados"] += 1
        else:
            contagem["deputados"]["ambiguosDescartados" if tipo == "ambiguo"
                                 else "semCasamento"] += 1
            nao_casados["deputados"].append({
                "id": dep["id"], "nome": dep["nome"], "uf": dep["uf"],
                "motivo": ("mais de uma candidatura a deputado federal em 2022 com o "
                           "mesmo nome normalizado na UF; descartado por ambiguidade"
                           if tipo == "ambiguo" else
                           "sem candidatura a deputado federal em 2022 com nome de "
                           "urna/civil/social exatamente igual ao nome parlamentar "
                           "na UF (não verificado; pode ser suplente em exercício "
                           "ou nome parlamentar divergente do nome de urna)")})

    for sen in sens:
        # prioridade à eleição mais recente; ambiguidade descarta sem fallback
        tipo, valor = casar(sen, idx_sen22)
        ano = 2022
        if tipo == "nenhum":
            tipo, valor = casar(sen, idx_sen18)
            ano = 2018
        if tipo == "unico":
            casados["senador"][sen["id"]] = (sen, ano, "Senador", valor)
            contagem["senadores"]["casados"] += 1
            contagem["senadores"][f"casados{ano}"] += 1
        else:
            contagem["senadores"]["ambiguosDescartados" if tipo == "ambiguo"
                                 else "semCasamento"] += 1
            nao_casados["senadores"].append({
                "id": sen["id"], "nome": sen["nome"], "uf": sen["uf"],
                "motivo": ("mais de uma candidatura a senador com o mesmo nome "
                           "normalizado na UF; descartado por ambiguidade"
                           if tipo == "ambiguo" else
                           "sem candidatura a senador em 2018 nem 2022 com nome de "
                           "urna/civil/social exatamente igual ao nome parlamentar "
                           "na UF (não verificado; pode ser suplente em exercício "
                           "ou nome parlamentar divergente do nome de urna)")})

    bens_por_ano = {}
    urls_bem = {}
    for ano in (2018, 2022):
        sqs = {sq for casa in casados.values()
               for (_, a, _, sq) in casa.values() if a == ano}
        bens_por_ano[ano], urls_bem[ano] = somar_bens(cache, ano, sqs)

    parlamentares = {}
    com_bens = Counter()
    for rotulo, casa in (("deputado", "camara"), ("senador", "senado")):
        for pid, (pessoa, ano, cargo, sq) in sorted(casados[rotulo].items()):
            total, n_bens = bens_por_ano[ano][sq]
            if n_bens:
                com_bens[rotulo] += 1
            parlamentares[f"{rotulo}:{pid}"] = {
                "casa": casa, "id": pid, "nome": pessoa["nome"], "uf": pessoa["uf"],
                "totalDeclarado": dinheiro(total), "numeroBens": n_bens,
                "anoEleicao": ano, "cargo": cargo,
                "status": "declarado" if n_bens else "sem_bens_na_base_tse",
                "fonte": urls_bem[ano], "coletadoEm": coletado_em,
            }

    def cobertura(chave, total_lista, rotulo):
        c = contagem[chave]
        return {"total": total_lista, "casados": c["casados"],
                "ambiguosDescartados": c["ambiguosDescartados"],
                "semCasamento": c["semCasamento"],
                "comBensDeclarados": com_bens[rotulo],
                "casadosSemBensNaBase": c["casados"] - com_bens[rotulo]}

    dados = {
        "coletadoEm": coletado_em,
        "fonte": {
            "consultaCand2022": url_consulta_2022,
            "consultaCand2018": url_consulta_2018,
            "bemCandidato2022": urls_bem[2022],
            "bemCandidato2018": urls_bem[2018],
            "orgao": "Tribunal Superior Eleitoral (dados abertos eleitorais)",
        },
        "metodologia": (
            "Deputados atuais casados com candidatura a deputado federal em 2022 e "
            "senadores atuais com candidatura a senador em 2022 (prioridade) ou 2018, "
            "por nome normalizado exato (urna, civil ou social) + UF. Só casamento "
            "único; ambíguo descartado e contado. Total = soma de VR_BEM_CANDIDATO "
            "dos bens do candidato casado; descrição do bem não é gravada. "
            "'sem_bens_na_base_tse' = candidato casado sem nenhum bem na base "
            "(total 0 na fonte, não é afirmação de patrimônio zero). Sem casamento "
            "= não verificado, nunca estimado."),
        "cobertura": {
            "deputados": cobertura("deputados", len(deps), "deputado"),
            "senadores": {**cobertura("senadores", len(sens), "senador"),
                          "casados2022": contagem["senadores"]["casados2022"],
                          "casados2018": contagem["senadores"]["casados2018"]},
        },
        "parlamentares": parlamentares,
        "naoCasados": nao_casados,
    }
    log(f"  deputados {contagem['deputados']['casados']}/{len(deps)} "
        f"(ambíguos {contagem['deputados']['ambiguosDescartados']}), "
        f"senadores {contagem['senadores']['casados']}/{len(sens)} "
        f"(2022: {contagem['senadores']['casados2022']}, "
        f"2018: {contagem['senadores']['casados2018']}, "
        f"ambíguos {contagem['senadores']['ambiguosDescartados']})")
    gravar("patrimonio.json", dados)


# ------------------------------------------------------- CEAPS histórico
def coletar_senado_historico(cache, sens, coletado_em):
    log("CEAPS histórico 2023-2025 (agregado, sem nota a nota)")
    ids_atuais = {s["id"] for s in sens}
    anos = {}
    for ano in (2023, 2024, 2025):
        notas = cache.baixar_json(CEAPS_URL.format(ano=ano), f"ceaps_{ano}.json")
        if not isinstance(notas, list) or not notas:
            raise SystemExit(f"CEAPS {ano}: fonte vazia ou formato inesperado; nada gravado")
        por_senador = {}
        total_ano = Decimal("0")
        sem_categoria = 0
        for nota in notas:
            # só os campos de agregação são lidos; fornecedor/documento/CPF-CNPJ
            # da nota nunca são retidos nem gravados
            sid = nota.get("codSenador")
            valor = Decimal(str(nota.get("valorReembolsado") or 0))
            categoria = (nota.get("tipoDespesa") or "").strip() or NAO_INFORMADO
            if categoria == NAO_INFORMADO:
                sem_categoria += 1
            mes = str(nota.get("mes") or NAO_INFORMADO)
            reg = por_senador.setdefault(sid, {
                "id": sid, "nomeFonte": nota.get("nomeSenador"),
                "total": Decimal("0"), "notas": 0,
                "porCategoria": defaultdict(Decimal), "porMes": defaultdict(Decimal)})
            reg["total"] += valor
            reg["notas"] += 1
            reg["porCategoria"][categoria] += valor
            reg["porMes"][mes] += valor
            total_ano += valor

        senadores = {}
        divergencias = []
        for sid, reg in sorted(por_senador.items(), key=lambda kv: (kv[0] is None, kv[0])):
            soma_cat = sum(reg["porCategoria"].values(), Decimal("0"))
            soma_mes = sum(reg["porMes"].values(), Decimal("0"))
            divergencia = dinheiro(soma_cat - soma_mes)
            if divergencia != 0:
                divergencias.append({"id": sid, "divergencia": divergencia})
            senadores[str(sid)] = {
                "id": sid, "nomeFonte": reg["nomeFonte"],
                "naListaAtual": sid in ids_atuais,
                "total": dinheiro(reg["total"]), "numeroNotas": reg["notas"],
                "porCategoria": {k: dinheiro(v) for k, v in
                                 sorted(reg["porCategoria"].items())},
                "porMes": {k: dinheiro(reg["porMes"][k]) for k in
                           sorted(reg["porMes"], key=lambda m: (len(m), m))},
                "conferencia": {"somaCategorias": dinheiro(soma_cat),
                                "somaMeses": dinheiro(soma_mes),
                                "divergencia": divergencia},
            }
        anos[str(ano)] = {
            "total": dinheiro(total_ano), "numeroNotas": len(notas),
            "notasSemCategoria": sem_categoria,
            "cobertura": {
                "senadoresNaFonte": len(por_senador),
                "naListaAtual": sum(1 for s in por_senador if s in ids_atuais),
                "foraDaListaAtual": sum(1 for s in por_senador if s not in ids_atuais),
            },
            "conferencia": {
                "somaCategoriasIgualSomaMeses": not divergencias,
                "divergencias": divergencias,
            },
            "senadores": senadores,
        }
        log(f"  {ano}: {len(notas)} notas, {len(por_senador)} senadores, "
            f"total R$ {dinheiro(total_ano):,.2f}, divergências {len(divergencias)}")

    gravar("senado-historico.json", {
        "coletadoEm": coletado_em,
        "fonte": {str(a): CEAPS_URL.format(ano=a) for a in (2023, 2024, 2025)},
        "metodologia": (
            "Soma de valorReembolsado das notas CEAPS de cada ano, agregada por "
            "senador, categoria (tipoDespesa) e mês. Nota individual, fornecedor e "
            "documento não são gravados. Categoria ausente na fonte entra como "
            "'Não informado na fonte'. Inclui senadores fora da lista atual "
            "(mandato encerrado/suplência no ano), marcados naListaAtual=false. "
            "Conferência: soma das categorias = soma dos meses por senador."),
        "anos": anos,
    })


# ------------------------------------------------------------ equipe Senado
GABINETE_RE = re.compile(r"^[A-Z0-9]+ - GABINETE D[AO] SENADORA? (.+)$")


def coletar_equipe_senado(cache, sens, coletado_em):
    log("equipe do Senado por gabinete (agregado, sem nomes de servidores)")
    bruto = cache.baixar_json(SERVIDORES_URL, "servidores.json")
    servidores = bruto.get("data") if isinstance(bruto, dict) else None
    if not servidores:
        raise SystemExit("servidores: fonte vazia ou formato inesperado; nada gravado")

    gabinetes = {}
    em_gabinete = 0
    for serv in servidores:
        nome_gabinete = None
        for nivel in serv.get("hierarquiaCompleta") or []:
            m = GABINETE_RE.match(nivel.get("nome") or "")
            if m:
                nome_gabinete = m.group(1).strip()
                break
        if not nome_gabinete:
            continue
        em_gabinete += 1
        # nome do servidor nunca é lido para a saída: só contadores agregados
        reg = gabinetes.setdefault(nome_gabinete, {
            "total": 0, "porVinculo": Counter(), "porFuncao": Counter(),
            "porCargo": Counter(), "porCategoria": Counter()})
        reg["total"] += 1
        reg["porVinculo"][serv.get("tipoVinculo") or NAO_INFORMADO] += 1
        reg["porFuncao"][serv.get("funcao") or NAO_INFORMADO] += 1
        reg["porCargo"][serv.get("cargo") or NAO_INFORMADO] += 1
        reg["porCategoria"][serv.get("categoria") or NAO_INFORMADO] += 1

    por_nome = defaultdict(list)
    for sen in sens:
        por_nome[normalizar(sen["nome"])].append(sen)

    casados, nao_casados = {}, []
    ids_casados = set()
    for nome_gabinete, reg in sorted(gabinetes.items()):
        agregado = {"total": reg["total"],
                    "porVinculo": dict(sorted(reg["porVinculo"].items())),
                    "porFuncao": dict(sorted(reg["porFuncao"].items())),
                    "porCargo": dict(sorted(reg["porCargo"].items())),
                    "porCategoria": dict(sorted(reg["porCategoria"].items()))}
        candidatos = por_nome.get(normalizar(nome_gabinete), [])
        if len(candidatos) == 1:
            sen = candidatos[0]
            ids_casados.add(sen["id"])
            casados[f"senador:{sen['id']}"] = {
                "casa": "senado", "id": sen["id"], "nome": sen["nome"],
                "uf": sen["uf"], "gabineteFonte": nome_gabinete, **agregado}
        else:
            nao_casados.append({
                "gabineteFonte": nome_gabinete, **agregado,
                "motivo": ("mais de um senador atual com o mesmo nome normalizado; "
                           "não atribuído" if candidatos else
                           "gabinete sem senador correspondente na lista atual por "
                           "nome normalizado exato (não verificado; pode ser nome "
                           "parlamentar divergente ou senador fora da lista)")})

    sem_gabinete = [{"id": s["id"], "nome": s["nome"], "uf": s["uf"]}
                    for s in sens if s["id"] not in ids_casados]
    log(f"  {len(servidores)} servidores na fonte, {em_gabinete} em "
        f"{len(gabinetes)} gabinetes; casados {len(casados)}/{len(sens)} senadores, "
        f"gabinetes não casados {len(nao_casados)}")
    gravar("equipe-senado.json", {
        "coletadoEm": coletado_em,
        "fonte": SERVIDORES_URL,
        "metodologia": (
            "Servidores cuja hierarquiaCompleta contém 'GABINETE DO SENADOR/"
            "DA SENADORA <nome>', contados por gabinete e agregados por vínculo, "
            "função, cargo e categoria. Nome de servidor nunca é gravado. Cargo/"
            "categoria ausentes na fonte (típico de comissionado) entram como "
            "'Não informado na fonte'. Casamento gabinete->senador por nome "
            "normalizado exato contra dados/senado/senadores.json; gabinete sem "
            "casamento fica agregado à parte, sem atribuição a um id."),
        "cobertura": {
            "servidoresNaFonte": len(servidores),
            "servidoresEmGabinetesDeSenador": em_gabinete,
            "gabinetesNaFonte": len(gabinetes),
            "senadoresCasados": len(casados),
            "senadoresNaListaAtual": len(sens),
            "gabinetesNaoCasados": len(nao_casados),
            "senadoresSemGabineteCasado": sem_gabinete,
        },
        "gabinetes": casados,
        "gabinetesNaoCasados": nao_casados,
    })


# ------------------------------------------------------------------ emendas
def coletar_emendas(deps, sens, coletado_em):
    log("mapa de autores de emendas (CGU) -> parlamentar atual")
    pasta = ROOT / "dados/emendas/2026/autores"
    arquivos = sorted(pasta.glob("*.json"))
    if not arquivos:
        raise SystemExit("nenhum arquivo em dados/emendas/2026/autores; nada gravado")

    por_nome = defaultdict(list)
    for dep in deps:
        por_nome[normalizar(dep["nome"])].append(("camara", dep))
    for sen in sens:
        por_nome[normalizar(sen["nome"])].append(("senado", sen))

    autores, nao_casados = {}, []
    contagem = Counter()
    for arquivo in arquivos:
        autor = json.loads(arquivo.read_text(encoding="utf-8"))
        codigo, nome = str(autor["codigo"]), autor["nome"]
        candidatos = por_nome.get(normalizar(nome), [])
        if len(candidatos) == 1:
            casa, pessoa = candidatos[0]
            autores[codigo] = {"casa": casa, "id": pessoa["id"], "nome": pessoa["nome"]}
            contagem[casa] += 1
        else:
            contagem["ambiguos" if candidatos else "semCasamento"] += 1
            nao_casados.append({
                "codigo": codigo, "nome": nome,
                "motivo": ("nome normalizado corresponde a mais de um parlamentar "
                           "atual; não atribuído" if candidatos else
                           "sem deputado/senador atual com nome normalizado "
                           "exatamente igual (não verificado; pode ser "
                           "ex-parlamentar, suplente não em exercício ou nome "
                           "parlamentar divergente)")})

    log(f"  {len(autores)}/{len(arquivos)} autores casados "
        f"(câmara {contagem['camara']}, senado {contagem['senado']}, "
        f"ambíguos {contagem['ambiguos']}, sem casamento {contagem['semCasamento']})")
    gravar("emendas-autor.json", {
        "coletadoEm": coletado_em,
        "fonte": "dados/emendas/2026/autores/*.json (autores individuais CGU já coletados)",
        "metodologia": (
            "Casamento por nome normalizado exato do autor CGU contra as listas "
            "atuais de deputados e senadores. Só casamento único entre as duas "
            "Casas; duvidoso não é forçado e entra em naoCasados com o motivo."),
        "cobertura": {"autores": len(arquivos), "casados": len(autores),
                      "camara": contagem["camara"], "senado": contagem["senado"],
                      "ambiguos": contagem["ambiguos"],
                      "semCasamento": contagem["semCasamento"]},
        "autores": autores,
        "naoCasados": nao_casados,
    })


# -------------------------------------------------------------- referências
def coletar_referencias(coletado_em):
    log("valores de referência (subsídio, auxílio-moradia, verba de gabinete)")
    # Valores informados para esta base; a verificação feita nesta coleta foi
    # em fontes públicas secundárias recentes, sem reconferência no texto do
    # ato oficial — por isso nenhum item sai como "conferido na fonte oficial".
    status = ("não reconferido no ato oficial nesta coleta; valor corrente em "
              "fontes públicas secundárias recentes — confirmar na Casa antes "
              "de publicar como conferido")
    referencias = [
        {"id": "subsidio-parlamentar", "titulo": "Subsídio mensal de deputado federal e senador",
         "casa": "camara_e_senado", "valorMensal": 46366.19,
         "ato": "Decreto Legislativo nº 172/2022",
         "vigencia": "desde fevereiro de 2025 (último degrau do decreto)",
         "fonte": "Decreto Legislativo nº 172/2022 (Congresso Nacional)"},
        {"id": "auxilio-moradia-camara", "titulo": "Auxílio-moradia de deputado federal",
         "casa": "camara", "valorMensal": 4253.00,
         "ato": "não verificado nesta coleta (ato da Mesa da Câmara)",
         "vigencia": "não verificado nesta coleta",
         "fonte": "Câmara dos Deputados (confirmar no portal da Casa)"},
        {"id": "auxilio-moradia-senado", "titulo": "Auxílio-moradia de senador (até)",
         "casa": "senado", "valorMensal": 5500.00,
         "ato": "não verificado nesta coleta (ato do Senado Federal)",
         "vigencia": "não verificado nesta coleta",
         "fonte": "Senado Federal (confirmar no portal da Casa)"},
        {"id": "verba-gabinete-camara", "titulo": "Verba de gabinete de deputado federal (até, para a equipe)",
         "casa": "camara", "valorMensal": 165806.07,
         "ato": "Ato da Mesa nº 243/2026 (Câmara dos Deputados)",
         "vigencia": "não verificado nesta coleta",
         "fonte": "Câmara dos Deputados (confirmar no portal da Casa)"},
    ]
    for ref in referencias:
        ref["statusVerificacao"] = status
        ref["ressalva"] = RESSALVA_REF
    gravar("referencias.json", {
        "coletadoEm": coletado_em,
        "metodologia": (
            "Tetos/valores de referência do mandato, iguais para todos os "
            "parlamentares da Casa; não são gasto nem recebimento individual "
            "(auxílio-moradia depende de não ocupar imóvel funcional; verba de "
            "gabinete paga a equipe, não o parlamentar)."),
        "ressalvaGeral": RESSALVA_REF,
        "referencias": referencias,
    })


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache-dir", default="/tmp/cofre-parlamentares-cache")
    ap.add_argument("--atualizar", action="store_true",
                    help="ignora o cache e baixa de novo das fontes")
    ap.add_argument("--apenas", default="",
                    help="lista separada por vírgula: patrimonio,senado-historico,"
                         "equipe-senado,emendas,referencias")
    args = ap.parse_args()

    todas = ["patrimonio", "senado-historico", "equipe-senado", "emendas", "referencias"]
    escolhidas = [s.strip() for s in args.apenas.split(",") if s.strip()] or todas
    invalidas = set(escolhidas) - set(todas)
    if invalidas:
        ap.error(f"bases desconhecidas: {sorted(invalidas)}")

    cache = Cache(args.cache_dir, atualizar=args.atualizar)
    deps, sens = carregar_listas()
    coletado_em = agora()
    log(f"deputados atuais: {len(deps)}; senadores atuais: {len(sens)}; "
        f"coletadoEm {coletado_em}")

    if "patrimonio" in escolhidas:
        coletar_patrimonio(cache, deps, sens, coletado_em)
    if "senado-historico" in escolhidas:
        coletar_senado_historico(cache, sens, coletado_em)
    if "equipe-senado" in escolhidas:
        coletar_equipe_senado(cache, sens, coletado_em)
    if "emendas" in escolhidas:
        coletar_emendas(deps, sens, coletado_em)
    if "referencias" in escolhidas:
        coletar_referencias(coletado_em)
    log("concluído.")


if __name__ == "__main__":
    main()
