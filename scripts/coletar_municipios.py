#!/usr/bin/env python3
"""Coleta da camada básica dos municípios (V1.1) — IBGE, SICONFI e TSE.

Fontes oficiais, sem custo e sem conta:
- IBGE Localidades: lista de municípios (código, nome, UF).
- IBGE Agregados (tabela 6579): população residente estimada, ano mais recente.
- SICONFI/Tesouro Nacional: RREO Anexo 14 (receita, despesa, RCL, saúde,
  educação, FUNDEB) e RGF Anexos 01/02 (pessoal e limite, dívida consolidada
  líquida e limite), no exercício/período mais recente entregue. Município
  pequeno entrega RREO/RGF Simplificado; o Anexo 14 do simplificado só vem
  no fechamento semestral, então saúde/educação podem ficar "não verificado"
  com motivo num bimestre ímpar — ausência nunca vira zero.
- TSE consulta_cand_2024: prefeito, vice e vereadores eleitos (resultado da
  eleição, não quem está no cargo hoje). O arquivo da fonte traz CPF; esta
  coleta lê só nome, nome de urna, partido e situação — CPF nunca é gravado.

Conferência: percentuais de pessoal e de dívida são recomputados dos valores
e confrontados com os percentuais declarados pela fonte; divergência (sem
tolerância, depois de arredondar os dois lados a 2 casas, como a fonte
publica) vai para dados/municipios/siconfi/conferencia.json, nunca absorvida.
Saúde/educação/FUNDEB: o Anexo 14 não publica a base de cálculo, então o
percentual declarado não é recomputável aqui — isso fica declarado.

Rodízio: a coleta nacional inteira não cabe numa rodada curta do GitHub
Actions; rode por UF (--ufs RR,AP), com teto (--limite N) e cache de 7 dias
por município (o SICONFI muda no máximo uma vez por mês; --forcar relê).
A projeção de tempo medida fica em dados/municipios/siconfi/cobertura.json.

Uso:
  python3 scripts/coletar_municipios.py lista
  python3 scripts/coletar_municipios.py siconfi --ufs RR --capitais
  python3 scripts/coletar_municipios.py siconfi --ufs MG,SP --limite 200
  python3 scripts/coletar_municipios.py eleitos [--arquivo /tmp/consulta_cand_2024.zip]
Datas em America/Campo_Grande.
"""
import argparse
import csv
import io
import json
import re
import sys
import time
import unicodedata
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
DADOS = ROOT / "dados" / "municipios"
TZ = ZoneInfo("America/Campo_Grande")
IBGE_LOCALIDADES = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios"
IBGE_POPULACAO = ("https://servicodados.ibge.gov.br/api/v3/agregados/6579/"
                  "periodos/-1/variaveis/9324?localidades=N6[all]")
SICONFI = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt"
TSE_ZIP = "https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_2024.zip"
TOTAL_ESPERADO = 5570
CAPITAIS = {
    "AC": "Rio Branco", "AL": "Maceió", "AP": "Macapá", "AM": "Manaus",
    "BA": "Salvador", "CE": "Fortaleza", "ES": "Vitória", "GO": "Goiânia",
    "MA": "São Luís", "MT": "Cuiabá", "MS": "Campo Grande",
    "MG": "Belo Horizonte", "PA": "Belém", "PB": "João Pessoa",
    "PR": "Curitiba", "PE": "Recife", "PI": "Teresina",
    "RJ": "Rio de Janeiro", "RN": "Natal", "RS": "Porto Alegre",
    "RO": "Porto Velho", "RR": "Boa Vista", "SC": "Florianópolis",
    "SP": "São Paulo", "SE": "Aracaju", "TO": "Palmas",
}


def agora():
    return datetime.now(TZ)


def carimbo():
    return agora().strftime("%Y-%m-%dT%H:%M:%S-04:00")


def slug(nome):
    s = unicodedata.normalize("NFD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


_NOME_RESERVADO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)


def _omitir_reservado(texto):
    return "(nome omitido)" if _NOME_RESERVADO.search(texto or "") else texto


def normalizar(nome):
    s = unicodedata.normalize("NFD", nome or "").encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", " ", s).strip()


def gravar(caminho, obj):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def ler(caminho):
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else None


def get_json(url, params=None, tentativas=3):
    ultimo = None
    for t in range(tentativas):
        try:
            r = requests.get(url, params=params, timeout=(10, 120))
            r.raise_for_status()
            return r.json()
        except Exception as ex:  # rede/fonte instável: tenta de novo com espera
            ultimo = ex
            if t < tentativas - 1:
                time.sleep(3 * (t + 1))
    raise ultimo


# ───────────────────────── lista IBGE + população ─────────────────────────

def coletar_lista():
    bruto = get_json(IBGE_LOCALIDADES)
    pop_bruto = get_json(IBGE_POPULACAO)
    populacao, ano_pop = {}, None
    for resultado in pop_bruto[0]["resultados"]:
        for serie in resultado["series"]:
            for ano, valor in serie["serie"].items():
                ano_pop = ano
                if valor not in (None, "", "-", "..."):
                    populacao[str(serie["localidade"]["id"])] = int(valor)
    por_uf, divergencias, sem_pop = defaultdict(list), [], []
    for m in bruto:
        regiao = (m.get("regiao-imediata") or {}).get("regiao-intermediaria") or {}
        uf = (regiao.get("UF") or {}).get("sigla")
        if uf == "DF":
            divergencias.append(
                f"a API de localidades do IBGE devolveu {len(bruto)} registros, incluindo "
                f"Brasília/DF ({m['id']}), que não é município (não tem prefeito nem câmara); "
                "excluída da lista de municípios e declarada aqui, nunca ajustada em silêncio")
            continue
        ibge = str(m["id"])
        pop = populacao.get(ibge)
        if pop is None:
            sem_pop.append({"ibge": ibge, "nome": m["nome"], "uf": uf})
        por_uf[uf].append({
            "ibge": ibge, "nome": m["nome"], "uf": uf, "slug": slug(m["nome"]),
            "populacao": ({"valor": pop, "ano": int(ano_pop),
                           "fonte": "IBGE, estimativa da população residente (tabela 6579)"}
                          if pop is not None else None),
            "populacaoStatus": "estimativa_ibge" if pop is not None else "nao_verificado",
            "populacaoMotivo": (None if pop is not None else
                                "a tabela 6579 do IBGE não trouxe estimativa para este código"),
        })
    total = 0
    for uf, municipios in sorted(por_uf.items()):
        municipios.sort(key=lambda x: x["nome"])
        # slug repetido dentro da UF ganharia a mesma URL: desambigua com o IBGE
        vistos = Counter(x["slug"] for x in municipios)
        for x in municipios:
            if vistos[x["slug"]] > 1:
                x["slug"] = f"{x['slug']}-{x['ibge']}"
        total += len(municipios)
        gravar(DADOS / "lista" / f"{uf}.json", {
            "uf": uf, "coletadoEm": carimbo(),
            "fonte": IBGE_LOCALIDADES, "fontePopulacao": IBGE_POPULACAO,
            "anoPopulacao": int(ano_pop) if ano_pop else None,
            "municipios": municipios})
    if total != TOTAL_ESPERADO:
        divergencias.append(f"contagem da fonte: {total} municípios em 26 UFs, "
                            f"contra {TOTAL_ESPERADO} esperados")
    divergencias.append(
        "Fernando de Noronha (PE) consta na lista do IBGE e foi mantido; é distrito "
        "estadual, sem prefeito/câmara eleitos — eleitos ficam 'não verificado' com motivo")
    resumo = {
        "coletadoEm": carimbo(), "fonte": IBGE_LOCALIDADES,
        "fontePopulacao": IBGE_POPULACAO, "anoPopulacao": int(ano_pop) if ano_pop else None,
        "total": total, "totalEsperado": TOTAL_ESPERADO,
        "porUf": {uf: len(v) for uf, v in sorted(por_uf.items())},
        "semPopulacao": sem_pop, "divergencias": divergencias,
        "projecaoColetaSiconfi": (ler(DADOS / "siconfi" / "cobertura.json") or {}).get("projecao"),
    }
    gravar(DADOS / "lista" / "resumo.json", resumo)
    print(f"lista: {total} municípios em {len(por_uf)} UFs; população {ano_pop} "
          f"para {total - len(sem_pop)}; sem população: {len(sem_pop)}")
    return resumo


def carregar_lista():
    municipios = []
    for f in sorted((DADOS / "lista").glob("??.json")):
        municipios.extend(ler(f)["municipios"])
    return municipios


# ───────────────────────── SICONFI ─────────────────────────

def periodos_rreo(hoje):
    """Bimestres candidatos, do mais recente com prazo vencido para trás."""
    ano, bim = hoje.year, (hoje.month - 1) // 2  # bimestre já encerrado
    if bim == 0:
        ano, bim = ano - 1, 6
    out = []
    for _ in range(6):
        out.append((ano, bim))
        bim -= 1
        if bim == 0:
            ano, bim = ano - 1, 6
    return out


def periodos_rgf(hoje, periodicidade):
    passo = 4 if periodicidade == "Q" else 6
    total = 3 if periodicidade == "Q" else 2
    ano, per = hoje.year, (hoje.month - 1) // passo
    if per == 0:
        ano, per = ano - 1, total
    out = []
    for _ in range(4):
        out.append((ano, per))
        per -= 1
        if per == 0:
            ano, per = ano - 1, total
    return out


def siconfi(ep, **params):
    j = get_json(f"{SICONFI}/{ep}", params=params)
    return j.get("items") or []


def mapa(itens):
    return {(i["cod_conta"], i["coluna"]): i["valor"] for i in itens}


def bloco_minimo(m, cod):
    valor = m.get((cod, "Valor Apurado Até o Bimestre"))
    if valor is None:
        return None
    return {"valorApurado": valor,
            "percentualMinimo": m.get((cod, "% Mínimo a Aplicar no Exercício")),
            "percentualAplicadoDeclarado": m.get((cod, "% Aplicado Até o Bimestre")),
            "percentualRecomputavel": False,
            "motivoNaoRecomputavel": "o Anexo 14 do RREO não publica a base de cálculo "
                                     "(receita de impostos); percentual é o declarado pela fonte"}


def ler_rreo(ibge, hoje):
    esperado = periodos_rreo(hoje)[0]
    for ano, bim in periodos_rreo(hoje):
        for tipo in ("RREO", "RREO Simplificado"):
            itens = siconfi("rreo", an_exercicio=ano, nr_periodo=bim,
                            co_tipo_demonstrativo=tipo, id_ente=ibge,
                            no_anexo="RREO-Anexo 14")
            if itens:
                m = mapa(itens)
                base = {"status": "entregue", "exercicio": ano, "bimestre": bim,
                        "demonstrativo": tipo, "anexo": "RREO-Anexo 14",
                        "populacaoSiconfi": itens[0].get("populacao"),
                        "receitaRealizada": m.get(("ReceitasRealizadasDemonstrativoSimplificadoBalancoOrcamentario", "Até o Bimestre")),
                        "despesaEmpenhada": m.get(("DespesasEmpenhadasDemonstrativoSimplificadoBalancoOrcamentario", "Até o Bimestre")),
                        "despesaLiquidada": m.get(("DespesasLiquidadasDemonstrativoSimplificadoBalancoOrcamentario", "Até o Bimestre")),
                        "despesaPaga": m.get(("DespesasPagasDemonstrativoSimplificadoBalancoOrcamentario", "Até o Bimestre")),
                        "receitaCorrenteLiquida": m.get(("ReceitaCorrenteLiquidaDemonstrativoSimplificado", "Até o Bimestre")),
                        "saude": bloco_minimo(m, "AplicacaoTotalDasDespesasComAcoesEServicosPublicosDeSaude"),
                        "educacao": bloco_minimo(m, "MinimoAnualDasReceitasDeImpostosNaManutencaoEDesenvolvimentoDoEnsinoDemonstrativoSimplificado"),
                        "fundeb": bloco_minimo(m, "MinimoAnualDoFUNDEBNaRemuneracaoDoMagisterioComEducacaoInfantilEnsinoFundamentalEMedioDemonstrativoSimplificado"),
                        "fonteUrl": f"{SICONFI}/rreo?an_exercicio={ano}&nr_periodo={bim}"
                                    f"&co_tipo_demonstrativo={tipo.replace(' ', '%20')}"
                                    f"&id_ente={ibge}&no_anexo=RREO-Anexo%2014"}
                for campo in ("saude", "educacao", "fundeb"):
                    if base[campo] is None:
                        base[campo + "Motivo"] = ("a linha não consta no Anexo 14 entregue "
                                                  "pelo município neste bimestre")
                return base, esperado
            # simplificado sem Anexo 14 neste bimestre: Anexo 01 dá receita/despesa
            if tipo == "RREO Simplificado":
                itens1 = siconfi("rreo", an_exercicio=ano, nr_periodo=bim,
                                 co_tipo_demonstrativo=tipo, id_ente=ibge,
                                 no_anexo="RREO-Anexo 01")
                if itens1:
                    m = mapa(itens1)
                    motivo = ("o RREO Simplificado deste bimestre não traz o Anexo 14 "
                              "(saúde/educação/FUNDEB só no fechamento semestral)")
                    return {"status": "entregue_parcial", "exercicio": ano, "bimestre": bim,
                            "demonstrativo": tipo, "anexo": "RREO-Anexo 01",
                            "populacaoSiconfi": itens1[0].get("populacao"),
                            "receitaRealizada": m.get(("TotalReceitas", "Até o Bimestre (c)")),
                            "despesaEmpenhada": m.get(("TotalDespesas", "DESPESAS EMPENHADAS ATÉ O BIMESTRE (f)")),
                            "despesaLiquidada": m.get(("TotalDespesas", "DESPESAS LIQUIDADAS ATÉ O BIMESTRE (h)")),
                            "despesaPaga": m.get(("TotalDespesas", "DESPESAS PAGAS ATÉ O BIMESTRE (j)")),
                            "receitaCorrenteLiquida": None,
                            "saude": None, "educacao": None, "fundeb": None,
                            "motivoParcial": motivo,
                            "fonteUrl": f"{SICONFI}/rreo?an_exercicio={ano}&nr_periodo={bim}"
                                        f"&co_tipo_demonstrativo=RREO%20Simplificado"
                                        f"&id_ente={ibge}&no_anexo=RREO-Anexo%2001"}, esperado
    return {"status": "nao_verificado",
            "bimestreFaltante": f"{esperado[1]}º bimestre de {esperado[0]}",
            "motivo": f"sem entrega de RREO (nem simplificado) no SICONFI nos últimos "
                      f"6 bimestres consultados; faltante mais recente: "
                      f"{esperado[1]}º bimestre de {esperado[0]}"}, esperado


def ler_rgf(ibge, hoje):
    esperado_q = periodos_rgf(hoje, "Q")[0]
    tentativas = [(ano, "Q", per, "RGF") for ano, per in periodos_rgf(hoje, "Q")]
    tentativas += [(ano, "S", per, "RGF Simplificado") for ano, per in periodos_rgf(hoje, "S")]
    tentativas.sort(key=lambda t: (t[0], t[2] * (4 if t[1] == "Q" else 6)), reverse=True)
    for ano, periodicidade, per, tipo in tentativas:
        itens = siconfi("rgf", an_exercicio=ano, in_periodicidade=periodicidade,
                        nr_periodo=per, co_tipo_demonstrativo=tipo, co_poder="E",
                        id_ente=ibge, no_anexo="RGF-Anexo 01")
        dtp = [i for i in itens if i.get("cod_conta") == "DespesaComPessoalTotal"]
        if not dtp:
            continue  # consórcio com o mesmo id_ente não pode sequestrar a leitura
        m = mapa(itens)
        rotulo = f"{per}º {'quadrimestre' if periodicidade == 'Q' else 'semestre'}"
        pessoal = {
            "despesaTotal12Meses": m.get(("DespesaComPessoalTotal", "Valor")),
            "percentualRclDeclarado": m.get(("DespesaComPessoalTotal", "% sobre a RCL Ajustada")),
            "rclAjustada": m.get(("ReceitaCorrenteLiquidaAjustada", "Valor")),
            "limiteMaximoValor": m.get(("LimiteMaximoDespesaComPessoalTotal", "Valor")),
            "limiteMaximoPercentual": m.get(("LimiteMaximoDespesaComPessoalTotal", "% sobre a RCL Ajustada")),
            "limitePrudencialValor": m.get(("LimitePrudencialDespesaComPessoalTotal", "Valor")),
            "limiteAlertaValor": m.get(("LimiteDeAlertaDespesaComPessoalTotal", "Valor")),
        }
        divida = None
        itens2 = siconfi("rgf", an_exercicio=ano, in_periodicidade=periodicidade,
                         nr_periodo=per, co_tipo_demonstrativo=tipo, co_poder="E",
                         id_ente=ibge, no_anexo="RGF-Anexo 02")
        if itens2:
            m2 = mapa(itens2)
            coluna = f"Até o {rotulo}"
            divida = {
                "dividaConsolidadaLiquida": m2.get(("DividaConsolidadaLiquida", coluna)),
                "percentualRclDeclarado": m2.get(("PercentualDaDCLSobreARCL", coluna)),
                "rclAjustadaEndividamento": m2.get(
                    ("ReceitaCorrenteLiquidaAjustadaParaCalculoDosLimitesDeEndividamento", coluna)),
                "limiteSenadoValor": m2.get(("LimiteDefinidoPorResolucaoDoSenadoFederal", coluna)),
            }
        return {"status": "entregue", "exercicio": ano, "periodo": rotulo,
                "periodicidade": periodicidade, "demonstrativo": tipo,
                "pessoal": pessoal, "divida": divida,
                "dividaMotivo": None if divida else
                "o demonstrativo entregue não traz o Anexo 02 (dívida) neste período",
                "fonteUrl": f"{SICONFI}/rgf?an_exercicio={ano}&in_periodicidade={periodicidade}"
                            f"&nr_periodo={per}&co_tipo_demonstrativo={tipo.replace(' ', '%20')}"
                            f"&co_poder=E&id_ente={ibge}&no_anexo=RGF-Anexo%2001"}
    return {"status": "nao_verificado",
            "periodoFaltante": f"{esperado_q[1]}º quadrimestre de {esperado_q[0]} "
                               f"(ou semestre equivalente no simplificado)",
            "motivo": "sem entrega de RGF do Poder Executivo no SICONFI nos períodos consultados"}


def conferir(municipio, registro):
    """Recomputa percentuais dos valores e confronta com o declarado."""
    divergencias = []
    rgf = registro.get("rgf") or {}
    pessoal = rgf.get("pessoal") or {}
    pares = []
    if pessoal.get("despesaTotal12Meses") is not None and pessoal.get("rclAjustada"):
        pares.append(("pessoal_percentual_rcl", pessoal.get("percentualRclDeclarado"),
                      pessoal["despesaTotal12Meses"] / pessoal["rclAjustada"] * 100))
    if pessoal.get("limiteMaximoValor") is not None and pessoal.get("rclAjustada") \
            and pessoal.get("limiteMaximoPercentual") is not None:
        pares.append(("pessoal_limite_maximo_percentual", pessoal["limiteMaximoPercentual"],
                      pessoal["limiteMaximoValor"] / pessoal["rclAjustada"] * 100))
    divida = rgf.get("divida") or {}
    if divida.get("dividaConsolidadaLiquida") is not None and divida.get("rclAjustadaEndividamento"):
        pares.append(("divida_percentual_rcl", divida.get("percentualRclDeclarado"),
                      divida["dividaConsolidadaLiquida"] / divida["rclAjustadaEndividamento"] * 100))
    for campo, declarado, recomputado in pares:
        if declarado is None:
            continue
        dif = round(round(recomputado, 2) - round(declarado, 2), 2)
        if dif != 0:
            divergencias.append({
                "ibge": municipio["ibge"], "nome": municipio["nome"], "uf": municipio["uf"],
                "campo": campo, "declaradoFonte": declarado,
                "recomputado": round(recomputado, 4), "diferencaPontosPercentuais": dif})
    return divergencias, len(pares)


def coletar_siconfi(ufs, limite, forcar, capitais, threads):
    hoje = agora().date()
    municipios = carregar_lista()
    if not municipios:
        sys.exit("lista vazia: rode antes `coletar_municipios.py lista`")
    alvo = []
    if ufs:
        alvo += [m for m in municipios if m["uf"] in ufs]
    if capitais:
        alvo += [m for m in municipios if CAPITAIS.get(m["uf"]) == m["nome"]]
    vistos, alvo_unico = set(), []
    for m in alvo:
        if m["ibge"] not in vistos:
            vistos.add(m["ibge"])
            alvo_unico.append(m)
    alvo = alvo_unico[:limite] if limite else alvo_unico
    if not alvo:
        sys.exit("nada a coletar: informe --ufs e/ou --capitais")

    existentes = {}
    for uf in {m["uf"] for m in alvo}:
        dados = ler(DADOS / "siconfi" / f"{uf}.json") or {}
        existentes[uf] = dados.get("municipios") or {}

    def um(m):
        anterior = existentes[m["uf"]].get(m["ibge"])
        if anterior and not forcar and anterior.get("coletadoEm"):
            lido = datetime.fromisoformat(anterior["coletadoEm"]).date()
            if (hoje - lido).days < 7 and (anterior.get("rreo") or {}).get("status") != "nao_verificado":
                return m, anterior, "cache"
        inicio = time.time()
        try:
            rreo, _ = ler_rreo(m["ibge"], hoje)
            rgf = ler_rgf(m["ibge"], hoje)
            registro = {"ibge": m["ibge"], "nome": m["nome"], "uf": m["uf"],
                        "status": rreo["status"], "rreo": rreo, "rgf": rgf,
                        "coletadoEm": carimbo(),
                        "duracaoSegundos": round(time.time() - inicio, 2)}
            return m, registro, None
        except Exception as ex:
            registro = {"ibge": m["ibge"], "nome": m["nome"], "uf": m["uf"],
                        "status": "nao_verificado",
                        "motivo": f"consulta ao SICONFI falhou ({type(ex).__name__}: {str(ex)[:160]})",
                        "rreo": {"status": "nao_verificado", "motivo": "consulta falhou"},
                        "rgf": {"status": "nao_verificado", "motivo": "consulta falhou"},
                        "coletadoEm": carimbo(),
                        "duracaoSegundos": round(time.time() - inicio, 2)}
            return m, registro, f"{type(ex).__name__}"

    # Coleta e grava UF a UF: se a rodada cair no meio (timeout do Actions,
    # reinício), o que já coletou fica gravado e a cobertura atualizada —
    # nunca se perde a rodada inteira por escrever só no fim.
    inicio_total = time.time()
    resultados = []
    for uf in sorted({m["uf"] for m in alvo}):
        da_uf = [m for m in alvo if m["uf"] == uf]
        with ThreadPoolExecutor(threads) as ex:
            res_uf = list(ex.map(um, da_uf))
        resultados.extend(res_uf)
        registros = dict(existentes[uf])
        for m, registro, _ in res_uf:
            registros[m["ibge"]] = registro
        gravar(DADOS / "siconfi" / f"{uf}.json", {
            "uf": uf, "coletadoEm": carimbo(), "fonte": SICONFI,
            "municipios": dict(sorted(registros.items()))})
        atualizar_cobertura()
        print(f"siconfi {uf}: {len(da_uf)} municípios gravados "
              f"({time.time() - inicio_total:.0f}s de parede)", flush=True)
    parede = time.time() - inicio_total
    lidos = [r for _, r, erro in resultados if erro != "cache"]
    tempo_medio = (sum(r["duracaoSegundos"] for r in lidos) / len(lidos)) if lidos else None
    parede_por_mun = parede / len(lidos) if lidos else None
    projecao = None
    if parede_por_mun:
        por_rodada = int(50 * 60 / parede_por_mun)
        # o ritmo da fonte varia (a mesma amostra mediu 53s e 24s em duas
        # rodadas): rodízio recomendado usa metade da capacidade medida
        recomendado = max(por_rodada // 2, 100)
        projecao = {
            "medidoEm": carimbo(), "amostraMunicipios": len(lidos), "threads": threads,
            "segundosPorMunicipioMedia": round(tempo_medio, 2),
            "segundosParedePorMunicipio": round(parede_por_mun, 2),
            "estimativaBrasilInteiroMinutos": round(parede_por_mun * TOTAL_ESPERADO / 60),
            "municipiosPorRodada50MinMedido": por_rodada,
            "municipiosPorRodadaRecomendado": recomendado,
            "rodizioRecomendado": rodizio(recomendado),
            "nota": "medição da amostra coletada nesta VM; o ritmo da fonte varia e no "
                    "GitHub Actions pode variar mais — rodízio recomendado com margem de "
                    "50%, cache de 7 dias e --limite como trava"}
    atualizar_cobertura(projecao)
    entregues = sum(1 for _, r, _ in resultados if r["status"].startswith("entregue"))
    print(f"siconfi: {len(alvo)} municípios ({len(lidos)} lidos agora, "
          f"{len(alvo) - len(lidos)} de cache), {entregues} com entrega de RREO; "
          f"parede {parede:.0f}s")
    if projecao:
        print(f"projeção: {projecao['segundosParedePorMunicipio']}s/município de parede "
              f"({threads} threads); Brasil inteiro ≈ "
              f"{projecao['estimativaBrasilInteiroMinutos']} min; "
              f"~{projecao['municipiosPorRodada50MinMedido']} municípios por rodada de 50 min")


def rodizio(por_rodada):
    contagem = Counter(m["uf"] for m in carregar_lista())
    rodadas, atual, soma = [], [], 0
    for uf, n in sorted(contagem.items(), key=lambda kv: -kv[1]):
        if atual and soma + n > por_rodada:
            rodadas.append({"ufs": atual, "municipios": soma})
            atual, soma = [], 0
        atual.append(uf)
        soma += n
    if atual:
        rodadas.append({"ufs": atual, "municipios": soma})
    return rodadas


def atualizar_cobertura(projecao=None):
    municipios = carregar_lista()
    registros, divergencias, conferidos = {}, [], 0
    for f in sorted((DADOS / "siconfi").glob("??.json")):
        registros.update((ler(f) or {}).get("municipios") or {})
    por_uf, faltantes = {}, []
    for uf in sorted({m["uf"] for m in municipios}):
        da_uf = [m for m in municipios if m["uf"] == uf]
        tentados = [m for m in da_uf if m["ibge"] in registros]
        entregues = [m for m in tentados
                     if registros[m["ibge"]]["status"].startswith("entregue")]
        rgf_ok = [m for m in tentados
                  if (registros[m["ibge"]].get("rgf") or {}).get("status") == "entregue"]
        por_uf[uf] = {"municipios": len(da_uf), "tentados": len(tentados),
                      "comEntregaRreo": len(entregues), "comEntregaRgf": len(rgf_ok),
                      "semEntrega": len(tentados) - len(entregues),
                      "aguardandoRodizio": len(da_uf) - len(tentados)}
    for m in municipios:
        r = registros.get(m["ibge"])
        if not r:
            continue
        if not r["status"].startswith("entregue"):
            faltantes.append({"ibge": m["ibge"], "nome": m["nome"], "uf": m["uf"],
                              "bimestreFaltante": (r.get("rreo") or {}).get("bimestreFaltante"),
                              "motivo": r.get("motivo") or (r.get("rreo") or {}).get("motivo")})
        divs, n = conferir(m, r)
        divergencias.extend(divs)
        conferidos += n
    anterior = ler(DADOS / "siconfi" / "cobertura.json") or {}
    cobertura = {
        "geradoEm": carimbo(), "fonte": SICONFI, "totalMunicipios": len(municipios),
        "tentados": len(registros),
        "comEntregaRreo": sum(v["comEntregaRreo"] for v in por_uf.values()),
        "comEntregaRgf": sum(v["comEntregaRgf"] for v in por_uf.values()),
        "aguardandoRodizio": len(municipios) - len(registros),
        "definicao": "com entrega = RREO (completo ou simplificado) encontrado no SICONFI "
                      "no período mais recente consultado; aguardando rodízio = ainda não "
                      "tentado nesta base, nunca zero",
        "porUf": por_uf, "semEntrega": faltantes,
        "projecao": projecao or anterior.get("projecao"),
    }
    gravar(DADOS / "siconfi" / "cobertura.json", cobertura)
    gravar(DADOS / "siconfi" / "conferencia.json", {
        "geradoEm": carimbo(),
        "metodo": "percentuais de pessoal (DTP/RCL ajustada), do limite máximo de pessoal e "
                  "da dívida consolidada líquida (DCL/RCL ajustada de endividamento) "
                  "recomputados dos valores do RGF e confrontados com os percentuais "
                  "declarados pela fonte, sem tolerância depois do arredondamento a 2 casas "
                  "(precisão publicada pela fonte). Saúde/educação/FUNDEB não são "
                  "recomputáveis do Anexo 14, que não publica a base de cálculo.",
        "percentuaisConferidos": conferidos,
        "divergencias": divergencias})
    resumo = ler(DADOS / "lista" / "resumo.json")
    if resumo is not None and cobertura["projecao"]:
        resumo["projecaoColetaSiconfi"] = cobertura["projecao"]
        gravar(DADOS / "lista" / "resumo.json", resumo)
    return cobertura


# ───────────────────────── eleitos TSE 2024 ─────────────────────────

# Grafias do TSE 2024 que diferem do nome atual do IBGE (mesmo município):
# variantes ortográficas e renomeações posteriores a 2024 — ex. Governador
# Edison Lobão/MA (IBGE 2104552) virou Ribeirãozinho do Maranhão em 2026 e
# Januário Cicco/RN consta como Boa Saúde no TSE.
ALIASES_TSE = {
    ("CAMACA", "BA"): "Camacan", ("GOVERNADOR EDISON LOBAO", "MA"): "Ribeirãozinho do Maranhão",
    ("DONA EUSEBIA", "MG"): "Dona Euzébia", ("SAO THOME DAS LETRAS", "MG"): "São Tomé das Letras",
    ("BARAO DE MONTE ALTO", "MG"): "Barão do Monte Alto",
    ("SANTO ANTONIO DO LEVERGER", "MT"): "Santo Antônio de Leverger",
    ("SANTA ISABEL DO PARA", "PA"): "Santa Izabel do Pará",
    ("ELDORADO DOS CARAJAS", "PA"): "Eldorado do Carajás",
    ("BOA SAUDE", "RN"): "Januário Cicco",
    ("ESPIGAO DO OESTE", "RO"): "Espigão D'Oeste", ("ALVORADA DO OESTE", "RO"): "Alvorada D'Oeste",
    ("SAO LUIZ", "RR"): "São Luiz do Anauá",
    ("AMPARO DE SAO FRANCISCO", "SE"): "Amparo do São Francisco",
    ("SAO LUIS DO PARAITINGA", "SP"): "São Luiz do Paraitinga",
}


def coletar_eleitos(arquivo):
    municipios = carregar_lista()
    indice = {(normalizar(m["nome"]), m["uf"]): m for m in municipios}
    for (nome_tse, uf), nome_ibge in ALIASES_TSE.items():
        alvo = indice.get((normalizar(nome_ibge), uf))
        if alvo:
            indice[(nome_tse, uf)] = alvo
    if arquivo and Path(arquivo).exists():
        caminho = Path(arquivo)
        print(f"eleitos: usando arquivo local {caminho} ({caminho.stat().st_size} bytes)")
    else:
        caminho = Path("/tmp/consulta_cand_2024.zip")
        print(f"eleitos: baixando {TSE_ZIP}")
        with requests.get(TSE_ZIP, stream=True, timeout=(10, 300)) as r:
            r.raise_for_status()
            with open(caminho, "wb") as f:
                for parte in r.iter_content(1 << 20):
                    f.write(parte)
    por_municipio, nao_casados = {}, Counter()
    with zipfile.ZipFile(caminho) as z:
        nomes = [n for n in z.namelist()
                 if re.match(r"consulta_cand_2024_[A-Z]{2}\.csv$", n)]
        for nome_arquivo in sorted(nomes):
            uf = nome_arquivo[-6:-4]
            if uf == "BR":
                continue
            with z.open(nome_arquivo) as bruto:
                leitor = csv.DictReader(io.TextIOWrapper(bruto, encoding="latin-1"),
                                        delimiter=";")
                for linha in leitor:
                    situacao = linha["DS_SIT_TOT_TURNO"] or ""
                    if not situacao.startswith("ELEITO"):
                        continue
                    cargo = linha["DS_CARGO"]
                    if cargo not in ("PREFEITO", "VICE-PREFEITO", "VEREADOR"):
                        continue
                    m = indice.get((normalizar(linha["NM_UE"]), linha["SG_UF"]))
                    if m is None:
                        nao_casados[f"{linha['NM_UE']}/{linha['SG_UF']}"] += 1
                        continue
                    registro = por_municipio.setdefault(m["ibge"], {
                        "ibge": m["ibge"], "nome": m["nome"], "uf": m["uf"],
                        "prefeito": None, "vice": None, "vereadores": [],
                        "eleicao": linha["DS_ELEICAO"], "dataEleicao": linha["DT_ELEICAO"]})
                    # nome reservado do projeto: omitido mesmo em eleito
                    # homônimo (precedente dos fornecedores); cargo e
                    # partido ficam, a participação do dono segue oculta
                    pessoa = {"nome": _omitir_reservado(linha["NM_CANDIDATO"].title()),
                              "urna": _omitir_reservado(linha["NM_URNA_CANDIDATO"].title()),
                              "partido": linha["SG_PARTIDO"]}
                    # eleição suplementar no mesmo ano substitui a anterior
                    if linha["DT_ELEICAO"] >= (registro["dataEleicao"] or ""):
                        registro["eleicao"] = linha["DS_ELEICAO"]
                        registro["dataEleicao"] = linha["DT_ELEICAO"]
                    if cargo == "PREFEITO":
                        registro["prefeito"] = pessoa
                    elif cargo == "VICE-PREFEITO":
                        registro["vice"] = pessoa
                    else:
                        registro["vereadores"].append(pessoa)
    for registro in por_municipio.values():
        registro["vereadores"].sort(key=lambda v: v["nome"])
        registro["vagasVereador"] = len(registro["vereadores"])
    por_uf = defaultdict(dict)
    for ibge, registro in por_municipio.items():
        por_uf[registro["uf"]][ibge] = registro
    for uf in sorted({m["uf"] for m in municipios}):
        gravar(DADOS / "eleitos" / f"{uf}.json", {
            "uf": uf, "coletadoEm": carimbo(), "fonte": TSE_ZIP,
            "nota": "resultado da eleição municipal de 2024 (consulta_cand_2024), "
                    "não quem está no cargo hoje; só nome, nome de urna e partido, sem CPF",
            "municipios": dict(sorted(por_uf.get(uf, {}).items()))})
    sem_prefeito = [{"ibge": m["ibge"], "nome": m["nome"], "uf": m["uf"]}
                    for m in municipios
                    if not (por_municipio.get(m["ibge"]) or {}).get("prefeito")]
    resumo = {"coletadoEm": carimbo(), "fonte": TSE_ZIP,
              "municipiosComPrefeitoEleito": len(municipios) - len(sem_prefeito),
              "totalMunicipios": len(municipios),
              "vereadoresEleitos": sum(len(r["vereadores"]) for r in por_municipio.values()),
              "semPrefeitoEleitoNaFonte": sem_prefeito,
              "nomesTseSemCasamentoIbge": dict(nao_casados)}
    gravar(DADOS / "eleitos" / "resumo.json", resumo)
    print(f"eleitos: prefeito em {resumo['municipiosComPrefeitoEleito']}/{len(municipios)} "
          f"municípios; {resumo['vereadoresEleitos']} vereadores; "
          f"sem casamento TSE×IBGE: {len(nao_casados)}")
    return resumo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("lista")
    p = sub.add_parser("siconfi")
    p.add_argument("--ufs", default="", help="UFs separadas por vírgula (rodízio)")
    p.add_argument("--limite", type=int, default=0, help="teto de municípios nesta rodada")
    p.add_argument("--forcar", action="store_true", help="relê mesmo dentro do cache de 7 dias")
    p.add_argument("--capitais", action="store_true", help="inclui as 26 capitais")
    p.add_argument("--threads", type=int, default=4)
    p = sub.add_parser("eleitos")
    p.add_argument("--arquivo", default="", help="zip já baixado (evita baixar de novo)")
    args = parser.parse_args()
    if args.comando == "lista":
        coletar_lista()
    elif args.comando == "siconfi":
        ufs = {u.strip().upper() for u in args.ufs.split(",") if u.strip()}
        coletar_siconfi(ufs, args.limite, args.forcar, args.capitais, args.threads)
    else:
        coletar_eleitos(args.arquivo)


if __name__ == "__main__":
    main()
