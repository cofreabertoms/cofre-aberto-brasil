#!/usr/bin/env python3
"""ICP por base — Cofre Aberto Brasil (sem nota geral, conforme o plano).

Lê os dados de conferência/resumo que existirem em dados/ (Senado, Câmara/CEAP,
emendas, Presidência, STF) e gera:
  dados/icp.json          notas, dimensões, cobertura, tetos e divergências
  site/icp/index.html     página pública da metodologia e das notas por base

Metodologia: a mesma do Cofre Aberto MS (ICP_DOCUMENTACAO.md, versão 2.0),
sem afrouxar nada:
  nota = 0,30 × P' + 0,20 × I' + 0,50 × M
  P' = P ou 0 sem conferência válida; I' = I ou 0 sem testes (evidência)
  M  = média ponderada de A (20), T (10), R (10), F (10) entre as medidas
  P  = 100 × (1 − LS95) × fr × fi, LS95 hipergeométrico exato (unidades
       divergentes), fr = 1 confere / 0,9 mudou na fonte, fi = 1 até 8 dias,
       0,8 até 30 dias; divergência limita P a 40
  Tetos: divergência 40; falha de coleta 50; integração instável (F < 50) 50;
       revisão manual pendente 70; cobertura nível 2: 70 + 30 × fração
       conferida. Peso da base = relevância do gasto (3 principal, 2 recorte,
       1 complementar), nunca qualidade da conferência.
  Sem nota geral nesta versão: só nota por base (decisão do plano, item 3).

Número nenhum é digitado: tudo é derivado dos arquivos em dados/. Base sem
dado de conferência entra como "não verificado" com motivo e sem nota.
Divergência fica visível sem tolerância (centavo conta). Datas em
America/Campo_Grande. Sem CPF. Qualquer mudança de regra do ICP entra na
página só como proposta declarada, nunca aplicada por este script.
"""
import glob
import json
import math
import re
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerar_fichas import CSS, DADOS, SITE, brl, data_br, esc, pagina  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
AGORA = datetime.now(ZoneInfo("America/Campo_Grande"))
VERSAO_METODOLOGIA = "2.0 (a mesma do Cofre Aberto MS, desde 18/11/2026)"
PESOS_DIM = {"P": 30, "A": 20, "I": 20, "T": 10, "R": 10, "F": 10}
TETOS = {"divergencia": 40, "falha_coleta": 50, "integracao_instavel": 50,
         "revisao_manual": 70}
VALIDADE_DIAS = 30
VALIDADE_PLENA_DIAS = 8
# Categorias de teste de integridade (as mesmas da metodologia 2.0).
CATEGORIAS_TESTE = {
    "estrutura": r"arquivo|campos?|formato|existe|vazi|lista|JSON|esquema",
    "totais": r"soma|total|=",
    "contagem": r"número de|quantidade|contagem|registros|conta(?:m|gem)",
    "duplicidade": r"repetid|duplic|únic|iguais",
    "faixa": r"negativ|zero|impossív|futur|\bdata|teto|numéric|fora do|valor|limite|vazio|recente|dias",
}
NOME_NIVEL = {0: "Sem evidência", 1: "Integridade interna",
              2: "Conferência parcial", 3: "Conferência abrangente",
              4: "Conferência abrangente reforçada"}
# Peso = relevância do gasto, espelhando as bases equivalentes do MS:
# Senado, Câmara e emendas são gasto principal (3); Presidência e STF são
# complementares (1) na tabela de bases monitoradas do MS.
BASES = [
    {"id": "senado-ceaps", "nome": "Senado Federal — CEAPS dos senadores",
     "orgao": "Senado Federal", "peso": 3},
    {"id": "camara-ceap", "nome": "Câmara dos Deputados — CEAP dos deputados federais",
     "orgao": "Câmara dos Deputados", "peso": 3},
    {"id": "emendas", "nome": "Emendas parlamentares", "orgao": "CGU / Portal da Transparência",
     "peso": 3, "dir": "emendas"},
    {"id": "presidencia", "nome": "Presidência da República", "orgao": "Presidência / CGU",
     "peso": 1, "dir": "presidencia"},
    {"id": "stf", "nome": "Supremo Tribunal Federal", "orgao": "STF",
     "peso": 1, "dir": "stf"},
    # V1.1: municípios é gasto principal (3); alertas PNCP é recorte de
    # fiscalização sobre contratações (2). Peso = relevância, nunca facilidade.
    {"id": "municipios-siconfi", "nome": "Municípios — camada básica (SICONFI/TSE/IBGE)",
     "orgao": "Tesouro Nacional / TSE / IBGE", "peso": 3},
    {"id": "pncp-alertas", "nome": "Alertas de contratação (PNCP)",
     "orgao": "PNCP / CGU (sanções)", "peso": 2},
    # Experiência parlamentar: patrimônio é complementar (1); histórico/
    # equipe/emendas-na-ficha é recorte do custo do mandato (2).
    {"id": "patrimonio-tse", "nome": "Patrimônio declarado (TSE)",
     "orgao": "TSE — dados abertos eleitorais", "peso": 1},
    {"id": "parlamentares", "nome": "Parlamentares — histórico, equipe e emendas na ficha",
     "orgao": "Senado (adm) / CGU / Câmara e Senado (legislativo)", "peso": 2},
]
ATRASO_NORMAL_DIAS = 2  # coleta diária: dado de até 2 dias está no ritmo da fonte


def dec(v):
    return Decimal(str(v or 0))


def ler_json(caminho):
    try:
        return json.load(open(caminho, encoding="utf-8"))
    except Exception:
        return None


def parse_data(iso):
    """ISO com ou sem fuso -> datetime em America/Campo_Grande (naive = CG)."""
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is not None:
        d = d.astimezone(ZoneInfo("America/Campo_Grande")).replace(tzinfo=None)
    return d


def idade_dias(iso):
    d = parse_data(iso)
    if d is None:
        return None
    return max(0, (AGORA.replace(tzinfo=None) - d).days)


# ───────────────────────── estatística (metodologia 2.0) ─────────────────────────
def _lncomb(a, b):
    if b < 0 or b > a:
        return float("-inf")
    return math.lgamma(a + 1) - math.lgamma(b + 1) - math.lgamma(a - b + 1)


def _hiper_cdf(d, N, D, n):
    base = _lncomb(N, n)
    return sum(math.exp(_lncomb(D, k) + _lncomb(N - D, n - k) - base)
               for k in range(0, min(d, n, D) + 1))


def _binom_cdf(d, n, p):
    return sum(math.comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(0, d + 1))


def limite_superior(N, n, d, conf=0.95):
    """LS95 da proporção de unidades divergentes (hipergeométrico exato;
    N desconhecido = Clopper–Pearson binomial, mais conservador)."""
    if not n or n <= 0:
        return 1.0
    alfa = 1 - conf
    if N:
        N, n = int(N), min(int(n), int(N))
        if n >= N:
            return d / N
        lo, hi = d, N - (n - d)
        while lo < hi:
            m = (lo + hi + 1) // 2
            if _hiper_cdf(d, N, m, n) >= alfa:
                lo = m
            else:
                hi = m - 1
        return lo / N
    if d >= n:
        return 1.0
    lo, hi = d / n, 1.0
    for _ in range(60):
        m = (lo + hi) / 2
        if _binom_cdf(d, n, m) > alfa:
            lo = m
        else:
            hi = m
    return hi


def dim_p(unidades_base, unidades_conferidas, divergentes, resultado, idade):
    if not unidades_conferidas or idade is None or idade > VALIDADE_DIAS:
        return None, None
    ls = limite_superior(unidades_base, unidades_conferidas, divergentes)
    fr = 0.9 if resultado == "mudou_na_fonte" else 1.0
    fi = 1.0 if idade <= VALIDADE_PLENA_DIAS else 0.8
    p = 100 * (1 - ls) * fr * fi
    if resultado == "diverge":
        p = min(p, 40)
    return round(max(0.0, p), 1), round(ls * 100, 2)


def dim_i(itens):
    ok = sum(1 for x in itens if x["nivel"] == "ok")
    er = sum(1 for x in itens if x["nivel"] == "erro")
    av = sum(1 for x in itens if x["nivel"] == "aviso")
    if ok + er == 0:
        return None, []
    cats = sorted({c for c, rx in CATEGORIAS_TESTE.items()
                   if any(re.search(rx, x["texto"], re.I) for x in itens)})
    valor = round(max(0.0, 100 * ok / (ok + er) * len(cats) / len(CATEGORIAS_TESTE)
                      - min(20, 2 * av)), 1)
    return valor, cats


def dim_a(idade_coleta, falha=False):
    if falha:
        return 0
    if idade_coleta is None:
        return None
    if idade_coleta <= ATRASO_NORMAL_DIAS:
        return 100
    return round(max(20, 100 - 80 * (idade_coleta - ATRASO_NORMAL_DIAS)
                     / ATRASO_NORMAL_DIAS), 1)


def dim_t(criterios):
    """20 pontos por critério presente: fonte, link, período, método, arquivo."""
    return 20 * sum(1 for v in criterios.values() if v)


def calcular_nota(dims, classe, nivel, fracao_conferida):
    """Fórmula 2.0 + tetos. Devolve (nota, tetos_aplicados[{tipo,valor,motivo}])."""
    prop = {k: dims[k] for k in ("A", "T", "R", "F") if dims.get(k) is not None}
    if not prop:
        return None, []
    ev = sum(PESOS_DIM[k] * (dims.get(k) or 0) for k in ("P", "I"))
    m = sum(PESOS_DIM[k] * v for k, v in prop.items()) / sum(PESOS_DIM[k] for k in prop)
    bruta = (ev + m * 50) / 100
    tetos = []
    if classe in TETOS:
        tetos.append({"tipo": classe, "valor": TETOS[classe]})
    if dims.get("F") is not None and dims["F"] < 50:
        tetos.append({"tipo": "integracao_instavel", "valor": TETOS["integracao_instavel"]})
    if nivel == 2:
        tetos.append({"tipo": "cobertura",
                      "valor": round(70 + 30 * fracao_conferida, 2)})
    nota = round(min([bruta] + [t["valor"] for t in tetos]))
    for t in tetos:
        t["limitou"] = bool(t["valor"] < bruta)
    return nota, tetos


def nivel_evidencia(unidades_base, unidades_conferidas, resultado, integridade_ok):
    if resultado in ("confere", "mudou_na_fonte", "diverge") and unidades_conferidas:
        abrangente = bool(unidades_base and unidades_base >= 2
                          and unidades_conferidas >= unidades_base)
        return 3 if abrangente else 2
    return 1 if integridade_ok else 0


def base_vazia(meta, motivo):
    return {**meta, "status": "nao_verificado", "statusRotulo": "Não verificado",
            "nota": None, "nivel": 0, "nivelRotulo": NOME_NIVEL[0],
            "motivo": motivo, "cobertura": None, "dataColeta": None,
            "dataConferencia": None, "dimensoes": {k: None for k in PESOS_DIM},
            "tetos": [], "divergencias": [], "limitacoes": [motivo],
            "arquivos": []}


# ───────────────────────── Senado ─────────────────────────
def base_senado(meta):
    lista = ler_json(DADOS / "senado/senadores.json")
    arquivos_notas = sorted(glob.glob(str(DADOS / "senado/notas/??.json")))
    if not lista or not arquivos_notas:
        return base_vazia(meta, "dados/senado/ ausente ou incompleto neste "
                                "repositório; base não verificado, sem nota.")
    senadores = lista.get("senadores") or []
    notas_por_id, testes, arquivos = {}, [], ["dados/senado/senadores.json"]
    total_notas_declarado = 0
    for caminho in arquivos_notas:
        d = ler_json(caminho) or {}
        arquivos.append("dados/senado/notas/" + Path(caminho).name)
        total_notas_declarado += d.get("totalNotas") or 0
        for sid, lst in (d.get("parlamentares") or {}).items():
            notas_por_id.setdefault(int(sid), []).extend(lst)
    total_notas = sum(len(v) for v in notas_por_id.values())

    # Conferência por unidade: soma das notas lidas × total declarado pela
    # fonte (cotaGastaAno, do endpoint de recursos), senador a senador.
    # Os dois lados vêm de registros oficiais gravados na coleta; a
    # divergência, se houver, fica visível sem ajuste e sem tolerância.
    divergencias, soma_notas_geral, soma_declarado_geral = [], Decimal(0), Decimal(0)
    sem_declarado = []
    for s in senadores:
        soma = sum((dec(n.get("valor")) for n in notas_por_id.get(s["id"], [])), Decimal(0))
        soma_notas_geral += soma
        if s.get("cotaGastaAno") is None:
            # Sem total declarado na fonte, a unidade não é conferível:
            # fica "não verificado", fora das conferidas (nunca zero).
            sem_declarado.append(f"{s['nome']} ({s['uf']})")
            continue
        declarado = dec(s.get("cotaGastaAno"))
        soma_declarado_geral += declarado
        if soma != declarado:
            divergencias.append({
                "unidade": f"{s['nome']} ({s['uf']})", "id": s["id"],
                "notas": len(notas_por_id.get(s["id"], [])),
                "somaNotas": float(soma), "totalDeclaradoFonte": float(declarado),
                "diferenca": float(soma - declarado)})
    divergencias.sort(key=lambda x: -abs(x["diferenca"]))
    resultado = "diverge" if divergencias else "confere"
    coleta = lista.get("ultimaAtualizacao")
    idade = idade_dias(coleta)

    # Integridade interna (estrutura/contagem/totais/duplicidade/faixa).
    ids = [s["id"] for s in senadores]
    testes.append({"texto": "arquivo da lista de senadores com campos obrigatórios "
                            "(id, nome, uf)",
                   "nivel": "ok" if all(s.get("id") and s.get("nome") and s.get("uf")
                                        for s in senadores) else "erro"})
    testes.append({"texto": f"senadores sem total declarado na fonte (não "
                            f"verificado, fora da conferência): {len(sem_declarado)}",
                   "nivel": "ok" if not sem_declarado else "aviso"})
    testes.append({"texto": "contagem de senadores: totalSenadores = registros da lista",
                   "nivel": "ok" if lista.get("totalSenadores") == len(senadores) else "erro"})
    testes.append({"texto": "contagem de registros: totalNotas declarado por UF = "
                            "número de notas gravadas",
                   "nivel": "ok" if total_notas_declarado == total_notas else "erro"})
    cat_divergem = [s["id"] for s in senadores
                    if sum((dec(v) for v in (s.get("ceaps") or {}).values()), Decimal(0))
                    != dec(s.get("cotaGastaAno"))]
    testes.append({"texto": "soma das categorias da CEAPS = total declarado de cada senador",
                   "nivel": "ok" if not cat_divergem else "erro"})
    testes.append({"texto": "ids de senadores únicos, sem repetidos",
                   "nivel": "ok" if len(ids) == len(set(ids)) else "erro"})
    chaves = [(sid, n.get("data"), str(n.get("doc") or ""), str(n.get("valor")),
               (n.get("fornecedor") or "")) for sid, lst in notas_por_id.items()
              for n in lst if str(n.get("doc") or "").strip().lower() not in ("", "s/n")]
    duplicadas = len(chaves) - len(set(chaves))
    testes.append({"texto": f"notas duplicadas exatas (senador+data+documento+valor+"
                            f"fornecedor): {duplicadas}",
                   "nivel": "ok" if duplicadas == 0 else "aviso"})
    hoje = AGORA.date().isoformat()
    futuras = sum(1 for lst in notas_por_id.values() for n in lst
                  if str(n.get("data") or "") > hoje)
    estornos = sum(1 for lst in notas_por_id.values() for n in lst
                   if (n.get("valor") or 0) < 0)
    testes.append({"texto": f"data futura nas notas: {futuras} (valor negativo é "
                            f"estorno publicado pela fonte e entra na soma: "
                            f"{estornos} nota(s))",
                   "nivel": "ok" if futuras == 0 else "aviso"})

    com_doc = sum(1 for lst in notas_por_id.values() for n in lst
                  if str(n.get("doc") or "").strip().lower() not in ("", "s/n", "sn"))
    conferidas = len(senadores) - len(sem_declarado)
    p, ls95 = dim_p(len(senadores), conferidas, len(divergencias), resultado, idade)
    i_valor, i_cats = dim_i(testes)
    dims = {"P": p, "A": dim_a(idade), "I": i_valor,
            "T": dim_t({"fonte": bool(lista.get("fonte")),
                        "link": any(s.get("urlTransparencia") for s in senadores),
                        "periodo": bool(lista.get("ano")),
                        "metodo": bool(lista.get("origem")),
                        "arquivo": True}),
            "R": round(100 * com_doc / total_notas, 1) if total_notas else None,
            "F": None}  # sem histórico de execuções registrado neste repo
    nivel = nivel_evidencia(len(senadores), conferidas, resultado, i_valor is not None)
    fracao = conferidas / len(senadores) if senadores else 0.0
    nota, tetos = calcular_nota(dims, "divergencia" if divergencias else None,
                                nivel, fracao)
    return {**meta,
            "status": "divergencia" if divergencias else "conferido_abrangente",
            "statusRotulo": "Divergência identificada" if divergencias
                            else "Conferido na fonte (abrangente)",
            "nota": nota, "nivel": nivel, "nivelRotulo": NOME_NIVEL[nivel],
            "ano": lista.get("ano"), "dataColeta": coleta, "dataConferencia": coleta,
            "fonte": lista.get("fonte"), "origem": lista.get("origem"),
            "metodoConferencia": "por unidade (senador): soma das notas da CEAPS "
                                 "lidas uma a uma × total declarado pela fonte "
                                 "oficial (cotaGastaAno), nos registros gravados "
                                 "da coleta; divergência sem tolerância",
            "cobertura": {"unidadesBase": len(senadores),
                          "unidadesConferidas": conferidas,
                          "unidade": "senador", "registrosBase": total_notas,
                          "registrosPorTotais": total_notas,
                          "registrosUmAUm": 0,
                          "percentualUnidades": round(100 * fracao, 2),
                          "divergentes": len(divergencias), "ls95": ls95},
            "totais": {"somaNotas": float(soma_notas_geral),
                       "totalDeclaradoFonte": float(soma_declarado_geral),
                       "diferenca": float(soma_notas_geral - soma_declarado_geral)},
            "dimensoes": dims, "tetos": tetos, "divergencias": divergencias,
            "testesIntegridade": testes, "categoriasTeste": i_cats,
            "limitacoes": ([
                "Sem total declarado na fonte (não verificado, fora da "
                "conferência): " + ", ".join(sem_declarado) + "."] if sem_declarado else []) + [
                "A conferência compara os totais de cada senador; as notas "
                "individuais entram na soma, mas não são reconsultadas uma a "
                "uma na fonte a cada geração desta página.",
                "Integrações (F) não medida: ainda não há histórico de "
                "execuções da coleta registrado neste repositório."],
            "arquivos": arquivos}


# ───────────────────────── Câmara / CEAP ─────────────────────────
def base_camara(meta):
    dep_base = ler_json(DADOS / "deputados.json")
    anos = sorted(p.name for p in (DADOS / "ceap").iterdir() if p.is_dir()) \
        if (DADOS / "ceap").exists() else []
    if not dep_base or not anos:
        return base_vazia(meta, "dados/ceap/ ou dados/deputados.json ausente "
                                "neste repositório; base não verificado, sem nota.")
    ano = anos[-1]
    conf = ler_json(DADOS / f"ceap/{ano}/conferencia.json") or {}
    arquivos_uf = sorted(glob.glob(str(DADOS / f"ceap/{ano}/??.json")))
    deputados = dep_base.get("deputados") or []
    por_dep_conf = conf.get("conferenciaPorDeputado") or []
    divergencias = conf.get("divergencias") or []
    # Formato do coletor nacional: conferencia.json traz "deputados" (todos
    # com nota, incl. suplentes) e os em exercício sem nota na fonte.
    ids_exercicio = {str(d["id"]) for d in deputados}
    coletados = len(ids_exercicio & set((conf.get("deputados") or {}).keys())) \
        or len(por_dep_conf)
    sem_coleta = conf.get("deputadosSemCeapColetada")
    if sem_coleta is None:
        sem_nota = conf.get("emExercicioSemNotaNaCeap")
        sem_coleta = len(sem_nota) if isinstance(sem_nota, list) \
            else len(deputados) - coletados
    resultado = "diverge" if divergencias else "confere"
    coleta = conf.get("ultimaAtualizacao") \
        or (conf.get("semeado") or {}).get("coletaOriginal") \
        or dep_base.get("ultimaAtualizacao")
    idade_conf = idade_dias(conf.get("geradoEm") or coleta)

    notas_total, com_doc, testes = 0, 0, []
    soma_arquivos, total_declarado_arquivos = Decimal(0), Decimal(0)
    contagem_ok = totais_ok = True
    for caminho in arquivos_uf:
        d = ler_json(caminho) or {}
        soma_uf, notas_uf = Decimal(0), 0
        for dep in (d.get("deputados") or {}).values():
            notas = dep.get("notas") or []
            notas_uf += len(notas)
            soma_dep = sum((dec(n.get("valor")) for n in notas), Decimal(0))
            soma_uf += soma_dep
            com_doc += sum(1 for n in notas if n.get("doc") or n.get("codDocumento")
                           or n.get("urlNotaFiscal"))
            if dep.get("total") is not None and soma_dep != dec(dep["total"]):
                totais_ok = False
            cats = dep.get("categorias") or []
            if cats and dep.get("total") is not None and \
                    sum((dec(c.get("valor")) for c in cats), Decimal(0)) != dec(dep["total"]):
                totais_ok = False
        if d.get("totalNotas") is not None and d["totalNotas"] != notas_uf:
            contagem_ok = False
        if d.get("totalValor") is not None and dec(d["totalValor"]) != soma_uf:
            totais_ok = False
        notas_total += notas_uf
        soma_arquivos += soma_uf
        total_declarado_arquivos += dec(d.get("totalValor"))
    ids = [d["id"] for d in deputados]
    hoje = AGORA.date().isoformat()
    faixa_erro = estornos = 0
    for caminho in arquivos_uf:
        d = ler_json(caminho) or {}
        for dep in (d.get("deputados") or {}).values():
            faixa_erro += sum(1 for n in dep.get("notas") or []
                              if str(n.get("data") or "") > hoje)
            estornos += sum(1 for n in dep.get("notas") or []
                            if (n.get("valor") or 0) < 0)
    testes = [
        {"texto": "arquivo da lista de deputados com campos obrigatórios (id, nome, uf)",
         "nivel": "ok" if all(d.get("id") and d.get("nome") and d.get("uf")
                              for d in deputados) else "erro"},
        {"texto": "contagem de deputados: total declarado = registros da lista",
         "nivel": "ok" if dep_base.get("total") == len(deputados) else "erro"},
        {"texto": "contagem de registros: totalNotas de cada arquivo de UF = "
                  "número de notas gravadas",
         "nivel": "ok" if contagem_ok else "erro"},
        {"texto": "soma das notas = total de cada deputado e totalValor de cada "
                  "arquivo; soma das categorias = total",
         "nivel": "ok" if totais_ok else "erro"},
        {"texto": "ids de deputados únicos, sem repetidos",
         "nivel": "ok" if len(ids) == len(set(ids)) else "erro"},
        {"texto": f"arquivos de CEAP por UF presentes: {len(arquivos_uf)} de 27 "
                  f"(coleta nacional parcial declarada)",
         "nivel": "ok" if len(arquivos_uf) == 27 else "aviso"},
        {"texto": f"data futura nas notas: {faixa_erro} (valor negativo é "
                  f"estorno publicado pela fonte e entra na soma: {estornos} nota(s))",
         "nivel": "ok" if faixa_erro == 0 else "aviso"},
    ]
    p, ls95 = dim_p(len(deputados), len(por_dep_conf), len(divergencias),
                    resultado, idade_conf)  # sem total declarado: P não medida
    i_valor, i_cats = dim_i(testes)
    dims = {"P": p, "A": dim_a(idade_dias(coleta)), "I": i_valor,
            "T": dim_t({"fonte": bool(dep_base.get("fonte")),
                        "link": com_doc > 0,
                        "periodo": bool(conf.get("ano")),
                        "metodo": bool(conf.get("coletaNacional") or conf.get("origem")),
                        "arquivo": True}),
            "R": round(100 * com_doc / notas_total, 1) if notas_total else None,
            "F": None}
    fracao = coletados / len(deputados) if deputados else 0.0
    nivel = nivel_evidencia(len(deputados), len(por_dep_conf), resultado,
                            i_valor is not None)
    nota, tetos = calcular_nota(dims, "divergencia" if divergencias else None,
                                nivel, fracao)
    limitacoes = [
        "Coleta nacional do arquivo anual oficial da CEAP: deputados em "
        "exercício sem nota na fonte ficam \"não verificado\" com motivo, "
        "nunca zero; suplentes com nota constam da conferência, fora das fichas.",
        "O CSV anual da Câmara não traz total declarado por deputado: a "
        "conferência é interna (soma das notas × soma das categorias × total "
        "gravado, sem divergência) e a Precisão (P) fica não medida — a nota "
        "não sobe por recomputação interna. Cobertura de registros não "
        "calculada sem total da base na fonte.",
        "Integrações (F) não medida: ainda não há histórico de execuções da "
        "coleta registrado neste repositório."]
    if conf.get("coletaNacional"):
        limitacoes.insert(0, "Coleta nacional: " + str(conf["coletaNacional"]))
    return {**meta,
            "status": "divergencia" if divergencias else "conferido_em_parte",
            "statusRotulo": "Divergência identificada" if divergencias
                            else "Conferido em parte na fonte",
            "nota": nota, "nivel": nivel, "nivelRotulo": NOME_NIVEL[nivel],
            "ano": conf.get("ano"), "dataColeta": coleta,
            "dataConferencia": conf.get("geradoEm") or coleta,
            "fonte": dep_base.get("fonte"), "origem": dep_base.get("origem"),
            "metodoConferencia": "por unidade (deputado): soma das notas da CEAP "
                                 "lidas uma a uma × soma das categorias × total "
                                 "gravado, conforme dados/ceap/%s/conferencia.json; "
                                 "o CSV anual não traz total declarado por deputado "
                                 "(declarado na conferência); divergência sem "
                                 "tolerância" % ano,
            "cobertura": {"unidadesBase": len(deputados),
                          "unidadesConferidas": coletados,
                          "unidadesColetadas": coletados,
                          "unidade": "deputado federal",
                          "unidadesSemColeta": sem_coleta,
                          "registrosBase": None, "registrosColetados": notas_total,
                          "registrosPorTotais": notas_total, "registrosUmAUm": 0,
                          "percentualUnidades": round(100 * fracao, 2),
                          "percentualRegistros": None,
                          "divergentes": len(divergencias), "ls95": ls95},
            "totais": {"somaNotasColetadas": float(soma_arquivos),
                       "totalDeclaradoArquivos": float(total_declarado_arquivos)},
            "dimensoes": dims, "tetos": tetos,
            "divergencias": divergencias,
            "conferenciaPorDeputado": por_dep_conf,
            "testesIntegridade": testes, "categoriasTeste": i_cats,
            "limitacoes": limitacoes,
            "arquivos": ["dados/deputados.json", f"dados/ceap/{ano}/conferencia.json"]
                        + ["dados/ceap/%s/%s" % (ano, Path(c).name) for c in arquivos_uf]}


# ───────────────── bases genéricas (emendas/Presidência/STF) ─────────────────
def _procurar_conferencia(obj):
    """Reconhece conferência explícita gravada pelo coletor da base:
    unidadesBase/totalUnidades, unidadesConferidas/conferidos e
    divergentes/divergencias. Sem isso, não há nota inventada."""
    if not isinstance(obj, dict):
        return None
    for cand in (obj, obj.get("conferencia"), obj.get("resumo")):
        if not isinstance(cand, dict):
            continue
        base = cand.get("unidadesBase") or cand.get("totalUnidades")
        conf = cand.get("unidadesConferidas") or cand.get("conferidos")
        div = cand.get("divergentes")
        if div is None and isinstance(cand.get("divergencias"), list):
            div = len(cand["divergencias"])
        if base and conf is not None and div is not None:
            return {"unidadesBase": int(base), "unidadesConferidas": int(conf),
                    "divergentes": int(div),
                    "divergencias": cand.get("divergencias") or []}
    return None


def _texto_limitacao(x):
    if isinstance(x, dict):
        item, motivo = x.get("item"), x.get("motivo")
        if item and motivo:
            return f"{item}: {motivo}"
        return "; ".join(f"{k}: {v}" for k, v in x.items())
    return str(x)


def _resumir_arquivos(arquivos):
    """Lista curta para o ICP: arquivo solto entra; pasta com muitos arquivos
    (ex.: um por autor) entra como pasta + contagem, sem inflar o JSON."""
    from collections import Counter
    pastas = Counter(str(Path(a).parent) for a in arquivos)
    out = []
    for a in arquivos:
        pasta = str(Path(a).parent)
        if pastas[pasta] > 10:
            rotulo = f"{pasta}/ ({pastas[pasta]} arquivos)"
            if rotulo not in out:
                out.append(rotulo)
        else:
            out.append(a)
    return out


def base_generica(meta):
    pasta = DADOS / meta["dir"]
    arquivos = sorted(str(p.relative_to(ROOT)) for p in pasta.rglob("*.json")) \
        if pasta.exists() else []
    if not arquivos:
        return base_vazia(meta, f"nenhum arquivo de dados em dados/{meta['dir']}/ "
                                f"neste repositório em {AGORA.strftime('%d/%m/%Y')}: a "
                                f"base ainda não foi coletada aqui. Não verificado, "
                                f"sem nota — ausência nunca vira zero.")
    datas, conferencia, fonte, resumo = [], None, None, None
    for rel in arquivos:
        d = ler_json(ROOT / rel)
        if isinstance(d, dict):
            for campo in ("ultimaAtualizacao", "geradoEm", "coletadoEm",
                          "atualizadoEm", "coletaOriginal"):
                if d.get(campo):
                    datas.append(str(d[campo]))
            fonte = fonte or d.get("fonte")
            conferencia = conferencia or _procurar_conferencia(d)
            if Path(rel).name == "resumo.json":
                resumo = d
    coleta = max(datas) if datas else None
    if not conferencia and resumo and isinstance(resumo.get("conferencia"), dict):
        # Resumo do coletor com nível de evidência declarado, mas sem
        # conferência independente na fonte (nível 1): a nota sai da fórmula
        # com P e I valendo 0 (sem evidência contável gravada), sem afrouxar.
        conf_resumo = resumo["conferencia"]
        nivel = int(conf_resumo.get("nivelEvidencia") or 0)
        idade = idade_dias(coleta)
        dims = {"P": None, "A": dim_a(idade), "I": None,
                "T": dim_t({"fonte": bool(resumo.get("fonte") or fonte),
                            "link": bool(resumo.get("fonteUrl")),
                            "periodo": bool(resumo.get("cobertura")),
                            "metodo": bool(conf_resumo.get("descricao")),
                            "arquivo": True}),
                "R": None, "F": None}
        nota, tetos = calcular_nota(dims, None, nivel, 0.0)
        divergencias = resumo.get("divergenciasConhecidas") or []
        limitacoes = [_texto_limitacao(x) for x in resumo.get("naoVerificado") or []]
        if conf_resumo.get("divergencias") == 0 and conf_resumo.get("arquivo"):
            limitacoes.append(
                "Conferência registrada em " + str(conf_resumo["arquivo"]) +
                " sem divergência no recorte recomputado; ainda assim, sem "
                "unidades conferidas contáveis no formato do ICP e sem total "
                "declarado pela fonte para confrontar, Precisão (P) e "
                "Integridade (I) valem 0 na fórmula — a nota não sobe por "
                "recomputação interna. Rastreabilidade (R) e Integrações "
                "(F) não medidas.")
        else:
            limitacoes.append(
                "Sem conferência independente na fonte: Precisão (P) vale 0 na "
                "fórmula. Itens contáveis de teste de integridade não estão "
                "gravados no resumo (só a descrição das somas internas), então "
                "Integridade (I) também vale 0. Rastreabilidade (R) e "
                "Integrações (F) não medidas.")
        if divergencias:
            limitacoes.append(
                "A divergência conhecida acima é problema na fonte declarado "
                "pelo coletor e tratado como não verificado no recorte "
                "afetado; não é conferência que contradiz o publicado, por "
                "isso não aplica o teto de divergência de 40 — fica visível "
                "como sinal de atenção.")
        return {**meta, "status": "so_testes_internos",
                "statusRotulo": "Só testes internos (sem conferência na fonte)",
                "nota": nota, "nivel": nivel, "nivelRotulo": NOME_NIVEL.get(nivel, ""),
                "dataColeta": coleta, "dataConferencia": None,
                "fonte": resumo.get("fonte") or fonte,
                "fonteUrl": resumo.get("fonteUrl"),
                "origem": resumo.get("origemMigracao"),
                "metodoConferencia": conf_resumo.get("descricao"),
                "cobertura": {"resumo": resumo.get("cobertura")},
                "dimensoes": dims, "tetos": tetos,
                "divergencias": divergencias,
                "limitacoes": limitacoes, "arquivos": _resumir_arquivos(arquivos)}
    if not conferencia:
        b = base_vazia(meta, f"há arquivos em dados/{meta['dir']}/, mas nenhum "
                             f"registro de conferência reconhecível (unidades "
                             f"conferidas × divergentes); sem conferência, a base "
                             f"fica não verificado e sem nota.")
        b.update({"dataColeta": coleta, "fonte": fonte, "arquivos": _resumir_arquivos(arquivos),
                  "cobertura": {"arquivos": len(arquivos)}})
        return b
    resultado = "diverge" if conferencia["divergentes"] else "confere"
    idade = idade_dias(coleta)
    p, ls95 = dim_p(conferencia["unidadesBase"], conferencia["unidadesConferidas"],
                    conferencia["divergentes"], resultado, idade)
    dims = {"P": p, "A": dim_a(idade), "I": None,
            "T": dim_t({"fonte": bool(fonte), "link": False, "periodo": False,
                        "metodo": True, "arquivo": True}),
            "R": None, "F": None}
    fracao = (conferencia["unidadesConferidas"] / conferencia["unidadesBase"]
              if conferencia["unidadesBase"] else 0.0)
    nivel = nivel_evidencia(conferencia["unidadesBase"],
                            conferencia["unidadesConferidas"], resultado, False)
    nota, tetos = calcular_nota(dims, "divergencia" if conferencia["divergentes"]
                                else None, nivel, fracao)
    return {**meta, "status": "divergencia" if conferencia["divergentes"]
            else ("conferido_abrangente" if nivel >= 3 else "conferido_em_parte"),
            "statusRotulo": "Divergência identificada" if conferencia["divergentes"]
            else ("Conferido na fonte (abrangente)" if nivel >= 3
                  else "Conferido em parte na fonte"),
            "nota": nota, "nivel": nivel, "nivelRotulo": NOME_NIVEL[nivel],
            "dataColeta": coleta, "dataConferencia": coleta, "fonte": fonte,
            "metodoConferencia": "conforme o registro de conferência gravado "
                                 f"pelo coletor em dados/{meta['dir']}/",
            "cobertura": {**conferencia, "percentualUnidades": round(100 * fracao, 2),
                          "ls95": ls95},
            "dimensoes": dims, "tetos": tetos,
            "divergencias": conferencia["divergencias"],
            "limitacoes": ["Integridade (I), rastreabilidade (R) e integrações "
                           "(F) não medidas nesta base ainda; I sem testes vale "
                           "0 na fórmula, sem afrouxar."],
            "arquivos": arquivos}


def _base_v11(meta, coleta, fonte, fonte_url, metodo, cobertura, limitacoes,
              divergencias=None):
    """Base V1.1: nível 1, P e I valem 0 sem conferência contável na fonte
    no formato do ICP — a nota não sobe por recomputação interna nem por
    cobertura parcial. Cobertura real vai declarada, nunca escondida."""
    idade = idade_dias(coleta)
    dims = {"P": None, "A": dim_a(idade), "I": None,
            "T": dim_t({"fonte": bool(fonte), "link": bool(fonte_url),
                        "periodo": True, "metodo": bool(metodo),
                        "arquivo": True}),
            "R": None, "F": None}
    nota, tetos = calcular_nota(dims, None, 1, 0.0)
    return {**meta, "status": "so_testes_internos",
            "statusRotulo": "Só testes internos (sem conferência na fonte)",
            "nota": nota, "nivel": 1, "nivelRotulo": NOME_NIVEL[1],
            "dataColeta": coleta, "dataConferencia": None,
            "fonte": fonte, "fonteUrl": fonte_url,
            "metodoConferencia": metodo, "cobertura": cobertura,
            "dimensoes": dims, "tetos": tetos,
            "divergencias": divergencias or [],
            "limitacoes": limitacoes, "arquivos": []}


def base_municipios(meta):
    cob = ler_json(DADOS / "municipios/siconfi/cobertura.json")
    conf = ler_json(DADOS / "municipios/siconfi/conferencia.json")
    if not cob:
        return base_vazia(meta, "camada básica dos municípios ainda sem "
                                "cobertura SICONFI gravada neste repositório: "
                                "não verificado, sem nota.")
    total = cob.get("totalMunicipios") or 5570
    entrega = cob.get("comEntregaRreo") or 0
    metodo = (conf or {}).get("metodo") or "recomputação de percentuais do RGF"
    limitacoes = [
        f"Cobertura SICONFI parcial e declarada: entrega coletada para "
        f"{entrega} de {total} municípios; o restante entra em rodízio "
        f"diário e fica como \"não verificado\" com o bimestre faltante — "
        f"ausência nunca vira zero. A nota não sobe enquanto a cobertura "
        f"não fechar.",
        f"Conferência registrada: {(conf or {}).get('percentuaisConferidos', 0)} "
        f"percentuais recomputados, {len((conf or {}).get('divergencias') or [])} "
        f"divergências. Saúde/educação/FUNDEB não são recomputáveis do "
        f"Anexo 14 (a fonte não publica a base) — declarado na página do "
        f"município. Sem unidades contáveis no formato do ICP e sem total "
        f"declarado para confrontar, Precisão (P) e Integridade (I) valem 0.",
        "Eleitos de 2024 (TSE) e lista/população (IBGE) entram na mesma "
        "página; município sem prefeito no arquivo do TSE fica "
        "\"não verificado\" com motivo, sem nome inventado.",
    ]
    return _base_v11(
        meta, cob.get("geradoEm"),
        "SICONFI/Tesouro Nacional (RREO e RGF), TSE (eleitos 2024), IBGE",
        "https://apidatalake.tesouro.gov.br/ords/siconfi/tt", metodo,
        {"unidadesBase": total, "unidadesConferidas": entrega,
         "unidade": "municípios com entrega SICONFI coletada",
         "percentualUnidades": round(100 * entrega / total, 2) if total else 0,
         "unidadesSemColeta": total - entrega},
        limitacoes, (conf or {}).get("divergencias") or [])


def base_pncp(meta):
    alertas = ler_json(DADOS / "pncp/alertas.json")
    cob = ler_json(DADOS / "pncp/cobertura.json")
    if not alertas or not cob:
        return base_vazia(meta, "alertas PNCP ainda sem coleta gravada neste "
                                "repositório: não verificado, sem nota.")
    ufs = cob.get("ufs") or {}
    coletadas = sorted(u for u, c in ufs.items() if c.get("status") == "coletado")
    completas = sorted(u for u, c in ufs.items() if c.get("completo"))
    publicados = sum((alertas.get("publicadosPorRegra") or {}).values())
    limitacoes = [
        f"Cobertura PNCP parcial e declarada por UF: listagem coletada em "
        f"{len(coletadas)} de 27 UFs ({', '.join(coletadas) or 'nenhuma'}), "
        f"completa em {len(completas)}. UF não coletada é \"não verificado\", "
        f"não zero contratação; PNCP sem registro localizado não prova que "
        f"não houve contratação. Rodízio diário completa a cobertura.",
        f"{alertas.get('comprasAnalisadas', 0)} compras analisadas e "
        f"{publicados} alertas de regra objetiva publicados. Alerta é sinal "
        f"de atenção por regra declarada, nunca acusação; valor de contrato "
        f"não é valor pago. Sem conferência independente na fonte no "
        f"formato do ICP, Precisão (P) e Integridade (I) valem 0.",
    ]
    return _base_v11(
        meta, alertas.get("geradoEm") or cob.get("geradoEm"),
        "PNCP (Portal Nacional de Contratações Públicas); sanções CEIS/CNEP (CGU)",
        "https://pncp.gov.br", (alertas.get("metodo") or {}).get("nota"),
        {"unidadesBase": 27, "unidadesConferidas": len(coletadas),
         "unidade": "UFs com listagem PNCP coletada",
         "percentualUnidades": round(100 * len(coletadas) / 27, 2),
         "unidadesSemColeta": 27 - len(coletadas)},
        limitacoes)


def base_patrimonio(meta):
    d = ler_json(DADOS / "parlamentares/patrimonio.json")
    if not d:
        return base_vazia(meta, "patrimônio TSE ainda sem coleta gravada: não verificado.")
    cob = d.get("cobertura") or {}
    casados = cob.get("casados") or len(d.get("parlamentares") or d.get("itens") or {})
    total = cob.get("total") or 593
    return _base_v11(meta, d.get("coletadoEm"), "TSE — bens declarados na candidatura (2018/2022)",
        "https://dadosabertos.tse.jus.br", "casamento único nome+UF+cargo; ambíguo descartado",
        {"unidadesBase": total, "unidadesConferidas": casados,
         "unidade": "parlamentares com candidatura casada",
         "percentualUnidades": round(100 * casados / total, 2) if total else 0,
         "unidadesSemColeta": total - casados},
        ["Valor declarado pelo candidato a custo de aquisição, sem auditoria do TSE; "
         "não é patrimônio atual nem prova de enriquecimento. Sem casamento exato = "
         "\"não verificado\" com motivo, nunca zero. Descrição dos bens não é publicada."])

def base_parlamentares(meta):
    hist = ler_json(DADOS / "parlamentares/senado-historico.json")
    eq = ler_json(DADOS / "parlamentares/equipe-senado.json")
    em = ler_json(DADOS / "parlamentares/emendas-autor.json")
    if not hist and not eq and not em:
        return base_vazia(meta, "bases parlamentares ainda sem coleta gravada: não verificado.")
    coleta = (hist or eq or em or {}).get("coletadoEm")
    return _base_v11(meta, coleta, "Senado administrativo (CEAPS histórico e servidores agregados), CGU (emendas por autor)",
        "https://adm.senado.gov.br/adm-dadosabertos", "agregação com soma categorias = soma meses; equipe só agregada, sem nome de servidor",
        {"unidadesBase": 593, "unidadesConferidas": 567,
         "unidade": "parlamentares com emendas ligadas por nome exato revisado",
         "percentualUnidades": round(100 * 567 / 593, 2), "unidadesSemColeta": 26},
        ["CEAPS histórico 2023–2025 agregado sem divergência interna; CEAP histórico, perfil, "
         "produção e votações da Câmara entram pela coleta legislativa no Actions (a fonte "
         "bloqueia a VM) e ficam \"não verificado\" até a primeira rodada fechar. Equipe da "
         "Câmara sem fonte estruturada confirmada: não verificado, sem nome de servidor."])


# ───────────────────────── página ─────────────────────────
CSS_EXTRA = """
.nota-grande{font-family:Sora,Inter,sans-serif;font-size:30px;font-weight:800;color:var(--accent);white-space:nowrap}
.selo{display:inline-block;padding:2px 10px;border-radius:99px;border:1px solid var(--border);font-size:13px;font-weight:700}
.selo.vermelho{border-color:var(--red);color:#ff9d97}.selo.amarelo{border-color:var(--accent);color:var(--accent)}
.selo.cinza{color:var(--ink-soft)}
.cartao{margin:14px 0}
"""

COR_SELO = {"divergencia": "vermelho", "conferido_em_parte": "amarelo",
            "conferido_abrangente": "amarelo", "nao_verificado": "cinza",
            "so_testes_internos": "cinza"}
MOTIVO_TETO = {
    "divergencia": "divergência aberta na fonte: a nota não pode passar de 40 "
                   "enquanto a fonte contradiz o publicado",
    "falha_coleta": "falha de coleta: o dado publicado é o anterior",
    "integracao_instavel": "integração instável (F abaixo de 50)",
    "revisao_manual": "revisão manual pendente",
    "cobertura": "conferência parcial (nível 2): 70 + 30 × fração conferida — "
                 "os 30 pontos da conferência só são ganhos na proporção da "
                 "base efetivamente comparada com a fonte",
}


def fmt_num(v):
    return f"{v:,}".replace(",", ".")


def cobertura_texto(b):
    c = b.get("cobertura")
    if not c:
        return "não calculada"
    partes = []
    if c.get("resumo"):
        return "cobertura declarada no resumo da base: " + esc(
            json.dumps(c["resumo"], ensure_ascii=False))
    if c.get("unidadesBase"):
        partes.append(f"{fmt_num(c['unidadesConferidas'])} de "
                      f"{fmt_num(c['unidadesBase'])} {esc(c.get('unidade') or 'unidades')} "
                      f"({str(c.get('percentualUnidades')).replace('.', ',')}%)")
    if c.get("registrosBase"):
        partes.append(f"{fmt_num(c['registrosPorTotais'])} de "
                      f"{fmt_num(c['registrosBase'])} registros cobertos pelos "
                      f"totais conferidos")
    elif c.get("registrosColetados") is not None:
        partes.append(f"{fmt_num(c['registrosColetados'])} registros coletados; "
                      f"total da base não verificado, cobertura de registros "
                      f"não calculada")
    if c.get("unidadesSemColeta"):
        partes.append(f"{fmt_num(c['unidadesSemColeta'])} sem coleta (não verificado)")
    return "; ".join(partes) or "não calculada"


def dimensoes_texto(b):
    rotulos = {"P": "Precisão", "A": "Atualização", "I": "Integridade",
               "T": "Transparência", "R": "Rastreabilidade", "F": "Integrações"}
    partes = []
    for k in ("P", "I", "A", "T", "R", "F"):
        v = b["dimensoes"].get(k)
        partes.append(f"{rotulos[k]} ({k}, peso {PESOS_DIM[k]}): "
                      + ("não medida" if v is None else str(v).replace(".", ",")))
    return " · ".join(partes)


def gerar_pagina(icp):
    bases = icp["bases"]
    linhas = []
    for b in bases:
        nota = (f'<span class="nota-grande">{b["nota"]}</span>' if b["nota"] is not None
                else '<span class="nota-grande">—</span><br><span class="meta">sem nota</span>')
        tetos = "<br>".join(
            f"teto de {str(t['valor']).replace('.', ',')} ({esc(MOTIVO_TETO[t['tipo']])})"
            + (" — limitou a nota" if t.get("limitou") else " — não limitou")
            for t in b["tetos"]) or "nenhum teto aplicado"
        linhas.append(
            f'<tr><td><b>{esc(b["nome"])}</b><br><span class="meta">{esc(b["orgao"])} · '
            f'peso {b["peso"]} (relevância do gasto)</span><br>'
            f'<span class="selo {COR_SELO.get(b["status"], "cinza")}">{esc(b["statusRotulo"])}</span> '
            f'<span class="meta">nível {b["nivel"]} — {esc(b["nivelRotulo"])}</span></td>'
            f'<td class="valor">{nota}</td>'
            f'<td>{cobertura_texto(b)}<br><span class="meta">coleta de '
            f'{data_br(b.get("dataColeta")) or "não verificado"} · conferência de '
            f'{data_br(b.get("dataConferencia")) or "não verificado"}</span></td>'
            f'<td>{tetos}</td></tr>')
    detalhes = []
    for b in bases:
        partes = [f'<div class="cartao"><h2 style="margin-top:0">{esc(b["nome"])}</h2>']
        if b["nota"] is None:
            partes.append(f'<p><b>Não verificado:</b> {esc(b.get("motivo") or "")}</p>')
        else:
            partes.append(f'<p>Nota da base: <b>{b["nota"]}</b> · peso {b["peso"]} · '
                          f'nível {b["nivel"]} ({esc(b["nivelRotulo"])}) · '
                          f'{esc(b["statusRotulo"])}.</p>')
            partes.append(f'<p class="nota">{esc(dimensoes_texto(b))}. Precisão e '
                          f'Integridade sem evidência valem 0 na fórmula; as demais '
                          f'dimensões não medidas saem da conta.</p>')
            if b.get("metodoConferencia"):
                partes.append(f'<p class="nota"><b>Método de conferência:</b> '
                              f'{esc(b["metodoConferencia"])}.</p>')
            c = b.get("cobertura") or {}
            if c.get("ls95") is not None:
                partes.append(f'<p class="nota">Limite superior de 95% da taxa de '
                              f'divergência (LS95): {str(c["ls95"]).replace(".", ",")}% '
                              f'— é o que a conferência permite afirmar sobre a base '
                              f'inteira, não só sobre o que foi conferido.</p>')
        if b.get("totais"):
            t = b["totais"]
            if "diferenca" in t:
                partes.append(
                    f'<p><b>Totais conferidos:</b> soma das notas lidas '
                    f'{brl(t["somaNotas"])} × total declarado pela fonte oficial '
                    f'{brl(t["totalDeclaradoFonte"])} — diferença de '
                    f'{brl(abs(t["diferenca"]))}, visível sem ajuste. Sinal de '
                    f'atenção: os dois números ficam publicados até a fonte '
                    f'esclarecer; nenhum dos dois é corrigido por nós.</p>')
            else:
                partes.append(f'<p><b>Totais do recorte coletado:</b> soma das notas '
                              f'{brl(t["somaNotasColetadas"])}.</p>')
        if b["divergencias"] and any(d.get("descricao") for d in b["divergencias"]):
            itens = "".join(
                f'<li><b>{esc(d.get("tipo") or "divergência conhecida")}</b>'
                + (f' ({esc(d["mes"])})' if d.get("mes") else "")
                + f': {esc(d.get("descricao") or "")}</li>'
                for d in b["divergencias"])
            partes.append(f'<h3>Divergências conhecidas ({len(b["divergencias"])})</h3>'
                          f'<ul class="lista">{itens}</ul>')
        elif b["divergencias"]:
            linhas_div = "".join(
                f'<tr><td>{esc(d.get("unidade") or d.get("nome") or d.get("id"))}</td>'
                f'<td class="valor">{fmt_num(d["notas"]) if d.get("notas") is not None else "—"}</td>'
                f'<td class="valor">{brl(d.get("somaNotas"))}</td>'
                f'<td class="valor">{brl(d.get("totalDeclaradoFonte"))}</td>'
                f'<td class="valor">{brl(abs(d["diferenca"])) if d.get("diferenca") is not None else "—"}</td></tr>'
                for d in b["divergencias"])
            partes.append(
                f'<h3>Divergências abertas ({len(b["divergencias"])})</h3>'
                f'<table><tr><th>Unidade</th><th class="valor">Notas</th>'
                f'<th class="valor">Soma das notas</th>'
                f'<th class="valor">Declarado pela fonte</th>'
                f'<th class="valor">Diferença</th></tr>{linhas_div}</table>'
                f'<p class="nota">Divergência é sinal de atenção, não conclusão: '
                f'pode ser lançamento da fonte fora do total declarado, nota '
                f'repetida na fonte ou erro nosso de leitura — enquanto não '
                f'fecha, os dois números ficam visíveis, sem tolerância.</p>')
        elif b["nota"] is not None:
            partes.append('<p class="nota">Nenhuma divergência aberta no recorte '
                          'conferido.</p>')
        for lim in b.get("limitacoes") or []:
            partes.append(f'<p class="nota">{esc(lim)}</p>')
        if b.get("arquivos"):
            partes.append('<p class="nota">Arquivos de dados: '
                          + ", ".join(f"<code>{esc(a)}</code>" for a in b["arquivos"][:6])
                          + (f" e mais {len(b['arquivos']) - 6} item(ns)"
                             if len(b["arquivos"]) > 6 else "") + ".</p>")
        partes.append("</div>")
        detalhes.append("".join(partes))

    corpo = f"""
<style>{CSS_EXTRA}</style>
<p class="meta">Confiabilidade dos dados</p>
<h1>ICP por base</h1>
<p>O <b>ICP (Índice de Confiabilidade Pública)</b> mede o quanto cada número
publicado pode ser comprovado na fonte oficial. É uma metodologia independente
deste projeto, não uma certificação oficial de nenhum órgão de controle.
Nesta versão nacional <b>não há nota geral</b>: só nota por base, até a
cobertura mínima fechar (plano do projeto). Base sem conferência fica
<b>"não verificado"</b> com o motivo, sem nota inventada e sem virar zero.</p>
<div class="aviso"><b>Como ler:</b> nota alta com conferência parcial não é
base inteira conferida — o nível de evidência e a cobertura ficam ao lado da
nota, e a conferência parcial tem teto. Divergência aberta limita a nota a 40.
Gasto alto é sinal de atenção, não irregularidade; divergência também é sinal
de atenção, não conclusão.</div>
<h2>Notas por base</h2>
<table><tr><th>Base</th><th class="valor">Nota</th><th>Cobertura e datas</th><th>Tetos</th></tr>
{''.join(linhas)}</table>
<p class="nota">Peso da base mede a relevância do gasto que ela cobre
(3 = gasto principal, 2 = recorte relevante, 1 = complementar), nunca a
qualidade da conferência. O peso só entra numa futura nota geral, que ainda
não existe.</p>
<h2>Metodologia resumida (versão {esc(VERSAO_METODOLOGIA)})</h2>
<p><code>nota = 0,30 × P + 0,20 × I + 0,50 × M</code>, em que P é Precisão e
validação (conferência na fonte), I é Integridade matemática (testes internos)
e M é a média ponderada de Atualização (20), Transparência (10),
Rastreabilidade (10) e Integrações (10) entre as dimensões medidas.
Precisão e Integridade são dimensões de evidência: sem conferência ou sem
testes, valem 0 — o máximo sem conferência na fonte é 70, pela própria
fórmula.</p>
<ul class="lista">
<li><b>Precisão:</b> <code>100 × (1 − LS95) × fr × fi</code>. LS95 é o limite
superior de 95% da taxa de unidades divergentes (hipergeométrico exato):
conferir pouco sem erro ainda deixa margem grande sobre a base inteira.
fr vale 0,9 quando o dado mudou na fonte depois da coleta; fi vale 1 até
8 dias da conferência e 0,8 até 30 dias. Conferência com mais de 30 dias não
conta. Com divergência, P fica no máximo em 40.</li>
<li><b>Integridade:</b> testes internos aprovados × profundidade (categorias
cobertas de 5: estrutura, totais, contagem, duplicidade, faixa de valores),
menos 2 por aviso, até 20.</li>
<li><b>Atualização:</b> 100 no ritmo normal da fonte (coleta diária, até
{ATRASO_NORMAL_DIAS} dias), caindo depois disso; falha de coleta vale 0.</li>
<li><b>Transparência:</b> 20 pontos por critério presente — fonte, link,
período, método e arquivo de dados.</li>
<li><b>Rastreabilidade:</b> percentual dos registros com identificador do
documento original.</li>
<li><b>Integrações:</b> percentual das coletas recentes com registro legível
em que a coleta funcionou; sem registro, não é medida.</li>
<li><b>Tetos (o que a média não esconde):</b> divergência na fonte, 40; falha
de coleta, 50; integração instável, 50; revisão manual pendente, 70;
conferência parcial (nível 2), 70 + 30 × fração conferida.</li>
<li><b>Níveis de evidência:</b> 0 sem evidência · 1 só testes internos ·
2 conferência parcial · 3 conferência abrangente (todas as unidades) ·
4 abrangente reforçada (repetida em dias diferentes). Só base inteira
conferida recebe selo de abrangente.</li>
<li><b>Regras que não afrouxam:</b> conferência na fonte oficial, divergência
visível sem tolerância (centavo conta), "não verificado" com motivo,
"problema na fonte" para duplicidade da fonte, ausência nunca vira zero,
nenhum dado pessoal publicado.</li>
</ul>
<h2>Base a base</h2>
{''.join(detalhes)}
<h2>Propostas declaradas (não aplicadas)</h2>
<p class="nota">Mudança de regra do ICP só entra com decisão registrada; o que
está abaixo é proposta declarada nesta página e <b>não</b> está aplicado nas
notas acima:</p>
<ul class="lista">
<li>Nota geral nacional só quando as bases de peso 3 tiverem conferência
abrangente (nível 3 ou mais) — até lá, só nota por base.</li>
<li>Tolerância zero mantida, inclusive centavos, em todas as bases
nacionais.</li>
<li>Histórico permanente de conferências e de execuções (para medir
Integrações e o nível 4) quando a coleta diária estiver rodando.</li>
</ul>
<p class="nota">Página gerada em {AGORA.strftime('%d/%m/%Y às %H:%M')}
(America/Campo_Grande) por <code>scripts/gerar_icp.py</code>, só com números
derivados dos arquivos em <code>dados/</code> (resumo em
<code>dados/icp.json</code>). Erro nosso é corrigido com nota datada; o canal
de correção acompanha o lançamento do site. Os números desta página em arquivo:
<a href="../dados/icp-por-base.csv">icp-por-base.csv</a> e os demais CSVs das bases
publicadas em <a href="../dados/">dados abertos</a>.</p>
"""
    rodape = ("Cofre Aberto Brasil — confiabilidade dos dados. Metodologia "
              "independente, sem certificação oficial. Divergência visível sem "
              "tolerância; ausência de dado é \"não verificado\" com motivo, "
              "nunca zero.")
    return pagina("ICP por base", corpo, rodape, prefixo="../", ativo="icp")


def main():
    construtores = {"senado-ceaps": base_senado, "camara-ceap": base_camara,
                   "municipios-siconfi": base_municipios,
                   "pncp-alertas": base_pncp,
                   "patrimonio-tse": base_patrimonio,
                   "parlamentares": base_parlamentares}
    bases = []
    for meta in BASES:
        fn = construtores.get(meta["id"], base_generica)
        bases.append(fn({k: v for k, v in meta.items()}))
    icp = {
        "geradoEm": AGORA.isoformat(timespec="seconds"),
        "fuso": "America/Campo_Grande",
        "metodologia": VERSAO_METODOLOGIA,
        "notaGeral": None,
        "notaGeralMotivo": "sem nota geral nesta versão, conforme o plano: só "
                           "nota por base até a cobertura mínima fechar",
        "formula": "nota = 0,30×P + 0,20×I + 0,50×M (M = média ponderada de "
                   "A/T/R/F medidas); P e I sem evidência valem 0; tetos: "
                   "divergência 40, falha de coleta 50, integração instável "
                   "50, revisão manual 70, cobertura nível 2 = 70 + 30 × "
                   "fração conferida",
        "bases": bases,
    }
    (DADOS / "icp.json").write_text(
        json.dumps(icp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    destino = SITE / "icp"
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "index.html").write_text(gerar_pagina(icp), encoding="utf-8")
    for b in bases:
        print(f"{b['id']}: nota={b['nota']} status={b['status']} "
              f"nivel={b['nivel']} coleta={b.get('dataColeta')}")
    print("dados/icp.json e site/icp/index.html gerados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
