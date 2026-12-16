#!/usr/bin/env python3
"""Cofre Aberto Brasil — coleta nacional do PNCP em rodízio por UF (V1.1).

Fonte oficial: Portal Nacional de Contratações Públicas (PNCP), API pública
de consulta. Por UF, lista as contratações diretas publicadas no ano —
dispensa (modalidade 8) e inexigibilidade (modalidade 9) de órgãos
municipais, estaduais e federais localizados na UF (filtro `uf` da própria
API, que usa a unidade do órgão) — e lê os resultados (fornecedor vencedor
e valor homologado por item) das compras homologadas priorizadas.

Por que só contratação direta: os alertas da V1.1 são regras objetivas sobre
dispensa/inexigibilidade (scripts/gerar_alertas.py). O endpoint de contratos
do PNCP não filtra por UF (conferido em 15/12/2026: o parâmetro `uf` é
ignorado e volta o país inteiro), então contrato entra pelo resultado da
compra, não por listagem nacional de contratos. PNCP sem registro localizado
não prova que não houve contratação: ausência é "não verificado", nunca zero.

Limite de consultas: scripts/pncp_limite.py (o mesmo do Cofre Aberto MS:
máx. 2 simultâneas, pausa global pós-429 respeitando o Retry-After).
Página de 50 é o máximo aceito neste endpoint (100/500 respondem 400,
conferido em 15/12/2026).

A listagem é lida integralmente (contagem conferida com o total declarado
pelo PNCP), mas só fica gravado o necessário para os alertas: toda dispensa
por valor (amparo 18/19), dispensa de outra hipótese a partir de R$ 50 mil e
inexigibilidade a partir de R$ 10 mil (valor homologado, ou estimado quando
não há homologado). O restante entra só no resumo de cobertura, com a
contagem declarada — guardar o país inteiro passaria de 900 mil registros
em 2026 (medido em 15/12/2026). A coleta anda mês a mês (do mais recente
para o mais antigo), então UF grande avança em rodadas sem recomeçar; mês
fechado já completo não é relido, os dois últimos meses sempre são (chegam
publicações atrasadas).

Resultados custam 1 consulta de itens + 1 por item com resultado, então são
lidos em ordem de prioridade para os alertas (dispensa por valor acima do
teto, depois inexigibilidades e dispensas por valor juntas, por valor decrescente) até
--limite-resultados por UF e acima de --piso-resultados. O que não foi lido
fica declarado em dados/pncp/cobertura.json — cobertura parcial nunca é
vendida como completa. Resultado já lido é preservado entre rodadas.

Sanções (--sancoes): baixa CEIS e CNEP do Portal da Transparência (CGU),
a mesma fonte do Cofre Aberto MS, e guarda só sanções a empresas (CNPJ) com
categoria que impede contratar e vigência alcançando o ano. Pessoa física
sancionada não entra (sem CPF, sem nome de sócio/servidor fora de MS).

Fornecedor pessoa física: só "pessoa física", sem nome e sem CPF (precedente
do MS). CPF embutido em nome de MEI ou no objeto é removido antes de gravar.
Datas em America/Campo_Grande.

Uso:
  python3 scripts/coletar_pncp.py [--ufs RR,AP] [--ano 2026]
      [--desde 2026-01-01] [--ate 2026-12-15] [--limite-paginas N]
      [--minutos N] [--limite-resultados N] [--piso-resultados 5000]
      [--sem-resultados] [--sancoes] [--so-sancoes]
Sem --ufs: rodízio — UFs nunca coletadas primeiro, depois as coletadas há
mais tempo, até esgotar --minutos (padrão 50, uma rodada do Actions).
"""
import argparse
import csv
import io
import json
import re
import sys
import threading
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pncp_limite  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DADOS = ROOT / "dados" / "pncp"
API = "https://pncp.gov.br/api"
UA = {"User-Agent": "Mozilla/5.0 (CofreAbertoBrasil; coleta PNCP por UF)"}
TZ = ZoneInfo("America/Campo_Grande")
UFS = ("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS "
       "RO RR SC SP SE TO").split()
MODALIDADES = {8: "Dispensa", 9: "Inexigibilidade"}
PAGINA = 50  # máximo aceito em contratacoes/publicacao (400 acima disso)
# Tetos da dispensa por valor em 2026 (Lei 14.133/2021, art. 75, I e II,
# atualizados pelo Decreto 12.807/2025, em vigor desde 1º/1/2026; os mesmos
# valores já usados no Cofre Aberto MS). Só servem aqui para priorizar a
# leitura de resultados; a regra do alerta vive em gerar_alertas.py.
TETO_OBRA, TETO_OUTROS = 130984.20, 65492.11
AMPARO_TETO = {18: TETO_OBRA, 19: TETO_OUTROS}  # amparoLegal 18=art.75,I; 19=art.75,II
_NOME_RESERVADO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)
_CPF_TEXTO = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)|\*{3}\.?\d{3}\.?\d{3}-?\*{2}")


def agora():
    return datetime.now(TZ)


def sem_cpf(t):
    """Remove CPF (inteiro ou mascarado) de nome/objeto e o nome reservado."""
    t = _CPF_TEXTO.sub("", str(t or ""))
    t = _NOME_RESERVADO.sub("(nome omitido)", t)
    return re.sub(r"\s{2,}", " ", t).strip(" -–")


def dig(t):
    return re.sub(r"\D", "", str(t or ""))


def eh_pj(ni):
    """CNPJ de 14 dígitos. CPF completado com zeros ("000"+CPF) não é PJ."""
    d = dig(ni)
    return len(d) == 14 and not d.startswith("000")


def get(url, params=None, tent=5):
    """GET pelo limitador do PNCP. Devolve (json|None, erro|None).
    204 = sem registros (json {}); 404 em itens/resultados = não localizado."""
    ultimo = None
    for t in range(tent):
        try:
            r = pncp_limite.requisitar(url, params=params, headers=UA, timeout=(10, 90))
            if r.status_code == 204:
                return {}, None
            if r.status_code == 200:
                return r.json(), None
            if r.status_code == 404:
                return None, "não localizado no PNCP (404)"
            if r.status_code == 429:
                pncp_limite.esperar(pncp_limite.espera_429(r))
                ultimo = "PNCP respondeu 429 (limite de consultas)"
                continue
            ultimo = f"PNCP respondeu {r.status_code}"
            if r.status_code not in (500, 502, 503, 504):
                return None, ultimo
        except (requests.RequestException, ValueError) as e:
            ultimo = f"falha de rede/leitura: {type(e).__name__}"
        time.sleep(4 * (t + 1))
    return None, ultimo or "o PNCP não respondeu"


def compra_resumo(x, uf):
    o = x.get("orgaoEntidade") or {}
    u = x.get("unidadeOrgao") or {}
    amp = x.get("amparoLegal") or {}
    cnpj_orgao = dig(o.get("cnpj"))
    ano, seq = x.get("anoCompra"), x.get("sequencialCompra")
    return {
        "id": x.get("numeroControlePNCP"),
        "uf": (u.get("ufSigla") or uf),
        "municipio": u.get("municipioNome"),
        "ibge": str(u.get("codigoIbge") or "") or None,
        "orgao": sem_cpf(o.get("razaoSocial"))[:160] or None,
        "cnpjOrgao": cnpj_orgao or None,
        "esfera": o.get("esferaId"), "poder": o.get("poderId"),
        "unidade": sem_cpf(u.get("nomeUnidade"))[:160] or None,
        "modalidade": x.get("modalidadeNome"), "modalidadeId": x.get("modalidadeId"),
        "amparoCodigo": amp.get("codigo"),
        "amparo": sem_cpf(amp.get("descricao"))[:220] or None,
        "numero": x.get("numeroCompra"), "processo": sem_cpf(x.get("processo"))[:80] or None,
        "objeto": sem_cpf(x.get("objetoCompra"))[:300] or None,
        "valorEstimado": x.get("valorTotalEstimado"),
        "valorHomologado": x.get("valorTotalHomologado"),
        "situacao": x.get("situacaoCompraNome"),
        "publicacao": (x.get("dataPublicacaoPncp") or "")[:10] or None,
        "srp": bool(x.get("srp")),
        "link": (f"https://pncp.gov.br/app/editais/{cnpj_orgao}/{ano}/{seq}"
                 if cnpj_orgao and ano and seq else None),
        "anoCompra": ano, "sequencial": seq,
    }


def listar(uf, modalidade, ini, fim, limite_paginas, prazo):
    """Lista uma UF+modalidade. Devolve (compras, paginas, total_declarado, erro)."""
    compras, pag, total, erro = [], 1, None, None
    while True:
        if limite_paginas and pag > limite_paginas:
            erro = f"limite de {limite_paginas} páginas por UF/modalidade nesta rodada"
            break
        if prazo and time.time() > prazo:
            erro = "tempo da rodada esgotado antes de terminar a listagem"
            break
        j, err = get(f"{API}/consulta/v1/contratacoes/publicacao",
                     {"dataInicial": ini, "dataFinal": fim,
                      "codigoModalidadeContratacao": modalidade, "uf": uf,
                      "pagina": pag, "tamanhoPagina": PAGINA})
        if err or j is None:
            erro = err or "o PNCP não respondeu"
            break
        if not j:  # 204
            total = 0
            break
        total = j.get("totalRegistros", total)
        for x in j.get("data") or []:
            compras.append(compra_resumo(x, uf))
        if pag >= (j.get("totalPaginas") or 1):
            break
        pag += 1
    return compras, pag if compras or total else 0, total, erro


def resultados_compra(c, max_itens=30):
    """Fornecedores vencedores de uma compra: itens + resultado por item.
    Devolve (fornecedores, erro). PF minimizada: sem nome, sem CPF.
    Compra com itens demais fica sem resultado lido, declarado: cada item
    custa uma consulta e uma compra de 100 itens travaria a rodada inteira."""
    base = f"{API}/pncp/v1/orgaos/{c['cnpjOrgao']}/compras/{c['anoCompra']}/{c['sequencial']}"
    itens, pag = [], 1
    while True:
        j, err = get(f"{base}/itens", {"pagina": pag, "tamanhoPagina": 500}, tent=3)
        if err or j is None:
            return None, err or "itens não lidos"
        itens += j if isinstance(j, list) else []
        if not isinstance(j, list) or len(j) < 500:
            break
        pag += 1
    com_resultado = [it for it in itens if it.get("temResultado")]
    if max_itens and len(com_resultado) > max_itens:
        return None, (f"compra com {len(com_resultado)} itens com resultado "
                      f"(limite de {max_itens} por compra nesta rodada)")
    forn = {}
    for it in itens:
        if not it.get("temResultado"):
            continue
        j, err = get(f"{base}/itens/{it.get('numeroItem')}/resultados", tent=3)
        if err or j is None:
            return None, err or "resultado de item não lido"
        for r in j if isinstance(j, list) else []:
            if r.get("dataCancelamento"):
                continue
            ni = dig(r.get("niFornecedor"))
            pj = eh_pj(ni)
            chave = ni if pj else "PF"
            f = forn.setdefault(chave, {
                "nome": (sem_cpf(r.get("nomeRazaoSocialFornecedor"))[:160] if pj
                         else "pessoa física"),
                "cnpj": ni if pj else None, "pessoaFisica": not pj,
                "natureza": (r.get("naturezaJuridicaNome") or None) if pj else None,
                "valor": 0.0, "itens": 0, "dataResultado": None})
            f["valor"] = round(f["valor"] + (r.get("valorTotalHomologado") or 0), 2)
            f["itens"] += 1
            d = (r.get("dataResultado") or "")[:10] or None
            if d and (not f["dataResultado"] or d > f["dataResultado"]):
                f["dataResultado"] = d
    return sorted(forn.values(), key=lambda f: -f["valor"]), None


RETENCAO_DISPENSA_OUTRA, RETENCAO_INEXIG = 50000.0, 10000.0


def reter(c):
    """Só o necessário para os alertas fica gravado (ver docstring)."""
    if c.get("modalidadeId") == 8 and c.get("amparoCodigo") in AMPARO_TETO:
        return True
    v = c.get("valorHomologado")
    if v is None:
        v = c.get("valorEstimado")
    if v is None:
        return False
    return v >= (RETENCAO_DISPENSA_OUTRA if c.get("modalidadeId") == 8
                 else RETENCAO_INEXIG)


def meses_do_periodo(ini_d, fim_d):
    """[(chave 'AAAA-MM', ini 'AAAAMMDD', fim 'AAAAMMDD')] do recente ao antigo."""
    out, ano, mes = [], fim_d.year, fim_d.month
    while (ano, mes) >= (ini_d.year, ini_d.month):
        ini_m = max(ini_d, date(ano, mes, 1))
        fim_m = min(fim_d, date(ano + (mes == 12), mes % 12 + 1, 1) - timedelta(days=1))
        out.append((f"{ano}-{mes:02d}", ini_m.strftime("%Y%m%d"), fim_m.strftime("%Y%m%d")))
        ano, mes = ano - (mes == 1), mes - 1 or 12
    return out


def prioridade(c):
    """Ordem de leitura de resultados: o que pode virar alerta forte primeiro."""
    v = c.get("valorHomologado") or 0
    teto = AMPARO_TETO.get(c.get("amparoCodigo"))
    if c.get("modalidadeId") == 8 and teto and v >= teto:
        return (0, -v)  # dispensa por valor acima do teto
    if c.get("modalidadeId") == 9 or (c.get("modalidadeId") == 8 and teto):
        # inexigibilidade e dispensa por valor na mesma fila, por valor:
        # separar as filas deixava fracionamento/sancionada sem dado por
        # muitas rodadas (medido na amostra RR/AP de 15/12/2026)
        return (1, -v)
    return (2, -v)


def carregar_json(caminho, padrao):
    try:
        return json.load(open(caminho, encoding="utf-8"))
    except Exception:
        return padrao


def cobertura_vazia(ano):
    return {"geradoEm": None, "ano": ano, "fuso": "America/Campo_Grande",
            "fonte": "Portal Nacional de Contratações Públicas (PNCP), API de consulta",
            "nota": ("Cobertura declarada por UF. Parcial nunca é completo; UF não coletada "
                     "é 'não verificado', não zero contratação. PNCP sem registro localizado "
                     "não prova que não houve contratação."),
            "ufs": {uf: {"status": "não coletado", "completo": False,
                         "falta": "listagem de dispensa e inexigibilidade do ano ainda não coletada"}
                    for uf in UFS}}


def coletar_uf(uf, args, ini, fim, prazo):
    caminho = DADOS / f"{uf}.json"
    anterior = carregar_json(caminho, {})
    compras = {c["id"]: c for c in anterior.get("compras") or [] if c.get("id")}
    meses_completos = set(anterior.get("mesesCompletos") or [])
    ini_d = datetime.strptime(ini, "%Y%m%d").date()
    fim_d = datetime.strptime(fim, "%Y%m%d").date()
    meses = meses_do_periodo(ini_d, fim_d)
    # os dois meses mais recentes sempre relidos (publicação atrasada)
    reler = {m[0] for m in meses[:2]}
    stats = {"paginas": 0, "registros": 0, "retidas": 0, "soResumo": 0,
             "totalDeclarado": {}, "erros": [], "mesesFeitos": [], "mesesPulados": []}
    orcamento_paginas = [args.limite_paginas or None]  # total da UF nesta rodada
    trava_stats = threading.Lock()

    def um_mes_modalidade(tarefa):
        chave_mes, ini_m, fim_m, mod = tarefa
        chave = f"{chave_mes}-{mod}"
        if chave in meses_completos and chave_mes not in reler:
            with trava_stats:
                stats["mesesPulados"].append(chave)
            return
        if prazo and time.time() > prazo:
            with trava_stats:
                stats["erros"].append(f"{chave}: tempo da rodada esgotado, fica para a próxima")
            return
        limite = None
        if orcamento_paginas[0] is not None:
            with trava_stats:
                limite = max(0, orcamento_paginas[0])
            if limite == 0:
                with trava_stats:
                    stats["erros"].append(f"{chave}: limite de páginas da rodada esgotado")
                return
        lista, paginas, total, erro = listar(uf, mod, ini_m, fim_m, limite, prazo)
        with trava_stats:
            stats["paginas"] += paginas
            stats["registros"] += len(lista)
            if orcamento_paginas[0] is not None:
                orcamento_paginas[0] -= paginas
            if total is not None:
                stats["totalDeclarado"][chave] = total
            if erro:
                stats["erros"].append(f"{chave}: {erro}")
            elif total is not None and len(lista) >= total:
                meses_completos.add(chave)
                stats["mesesFeitos"].append(chave)
            else:
                stats["erros"].append(
                    f"{chave}: {len(lista)} de {total} registros declarados pelo PNCP")
            for c in lista:
                if not reter(c):
                    stats["soResumo"] += 1
                    continue
                stats["retidas"] += 1
                antiga = compras.get(c["id"]) or {}
                if antiga.get("fornecedores") is not None:
                    c["fornecedores"] = antiga["fornecedores"]
                    c["resultadosLidosEm"] = antiga.get("resultadosLidosEm")
                compras[c["id"]] = c

    tarefas = [(chave, i, f, mod) for chave, i, f in meses for mod in MODALIDADES]
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(um_mes_modalidade, tarefas))
    lista = sorted(compras.values(), key=lambda c: (c.get("publicacao") or "", c["id"] or ""))

    def gravar():
        DADOS.mkdir(parents=True, exist_ok=True)
        saida = {"uf": uf, "ano": args.ano,
                 "coletadoEm": agora().isoformat(timespec="seconds"),
                 "fuso": "America/Campo_Grande",
                 "fonte": "Portal Nacional de Contratações Públicas (PNCP), API de consulta",
                 "periodo": {"de": ini, "ate": fim},
                 "modalidades": list(MODALIDADES.values()),
                 "retencao": ("gravadas: dispensa por valor (amparo 18/19) todas; dispensa de "
                              "outra hipótese >= R$ 50.000; inexigibilidade >= R$ 10.000; "
                              "o restante só contou no resumo de cobertura"),
                 "mesesCompletos": sorted(meses_completos),
                 "compras": lista}
        caminho.write_text(json.dumps(saida, ensure_ascii=False, separators=(",", ":")),
                           encoding="utf-8")
        return saida

    gravar()  # checkpoint da listagem: rodada interrompida não perde o lido
    # resultados priorizados
    homologadas = [c for c in lista if c.get("valorHomologado") is not None]
    pendentes = [c for c in homologadas if c.get("fornecedores") is None
                 and (c.get("valorHomologado") or 0) >= args.piso_resultados
                 # compra grande demais para o limite de itens não é retentada
                 # toda rodada; o erro declarado fica gravado nela
                 and "itens com resultado" not in (c.get("resultadosErro") or "")]
    pendentes.sort(key=prioridade)
    lidas = erros_res = tentadas = 0
    if not args.sem_resultados:
        fila = pendentes[:args.limite_resultados] if args.limite_resultados else pendentes
        trava = threading.Lock()

        def ler(c):
            nonlocal lidas, erros_res, tentadas
            if prazo and time.time() > prazo:
                return
            forn, err = resultados_compra(c, args.max_itens_resultado)
            with trava:
                tentadas += 1
                if err:
                    erros_res += 1
                    c["resultadosErro"] = err
                else:
                    c["fornecedores"] = forn
                    c["resultadosLidosEm"] = agora().date().isoformat()
                    c.pop("resultadosErro", None)
                    lidas += 1
                if tentadas % 50 == 0:
                    print(f"  {uf}: resultados {tentadas}/{len(fila)} tentadas "
                          f"({lidas} lidas, {erros_res} erros)", flush=True)
                    gravar()  # checkpoint

        with ThreadPoolExecutor(4) as ex:  # o limitador segura 2 consultas reais
            list(ex.map(ler, fila))
    com_resultado = sum(1 for c in homologadas if c.get("fornecedores") is not None)
    meses_esperados = {f"{chave}-{mod}" for chave, _, _ in meses for mod in MODALIDADES}
    meses_faltantes = sorted(meses_esperados - meses_completos)
    listagem_completa = not meses_faltantes
    falta = []
    if meses_faltantes:
        falta.append(f"listagem incompleta: faltam {len(meses_faltantes)} de "
                     f"{len(meses_esperados)} mês/modalidade "
                     f"({', '.join(meses_faltantes[:6])}"
                     f"{'…' if len(meses_faltantes) > 6 else ''})")
    if stats["erros"]:
        falta.append("erros nesta rodada: " + "; ".join(stats["erros"][:4]))
    if com_resultado < len(homologadas):
        falta.append(f"resultados (fornecedor) lidos em {com_resultado} de {len(homologadas)} "
                     f"compras homologadas gravadas (piso R$ {args.piso_resultados:,.2f} e "
                     "limite por rodada; prioridade declarada no coletor)")
    saida = gravar()
    cob = {"status": "coletado" if listagem_completa else "parcial",
           "completo": bool(listagem_completa and com_resultado == len(homologadas)),
           "listagemCompleta": listagem_completa,
           "periodo": {"de": ini, "ate": fim}, "coletadoEm": saida["coletadoEm"],
           "paginasLidasNestaRodada": stats["paginas"],
           "registrosLidosNestaRodada": stats["registros"],
           "registrosSoResumoNestaRodada": stats["soResumo"],
           "totalDeclaradoPncpPorMesModalidade": stats["totalDeclarado"],
           "meses": {"esperados": len(meses_esperados),
                     "completos": len(meses_esperados & meses_completos),
                     "faltantes": meses_faltantes},
           "comprasGravadas": len(lista),
           "resultados": {"homologadas": len(homologadas), "comFornecedorLido": com_resultado,
                          "lidasNestaRodada": lidas, "errosNestaRodada": erros_res,
                          "pisoValorHomologado": args.piso_resultados},
           "falta": "; ".join(falta) if falta else None}
    print(f"  {uf}: {stats['registros']} registros em {stats['paginas']} páginas nesta "
          f"rodada ({stats['retidas']} gravadas, {stats['soResumo']} só no resumo); "
          f"meses {cob['meses']['completos']}/{len(meses_esperados)}; resultados "
          f"{com_resultado}/{len(homologadas)} homologadas (+{lidas} nesta rodada)"
          + (f"; ERROS: {'; '.join(stats['erros'][:3])}" if stats["erros"] else ""), flush=True)
    return cob, stats


# ── Sanções CEIS/CNEP (CGU) ────────────────────────────────────────────────
URL_SANCOES = "https://portaldatransparencia.gov.br/download-de-dados/{}/{}"
IMPEDE = re.compile(r"IMPEDIMENTO|SUSPENS|INIDONE|PROIBI", re.I)


def _iso_br(br):
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", br or "")
    return f"{m[3]}-{m[2]}-{m[1]}" if m else None


def baixar_sancoes(ano):
    """CEIS+CNEP: só empresa (CNPJ), categoria impeditiva, vigência no ano.
    Devolve dict pronto para gravar; falha vira 'não verificado' com motivo,
    preservando o arquivo anterior quando existir."""
    caminho = DADOS / "sancoes.json"
    anterior = carregar_json(caminho, None)
    sancoes, arquivos, linhas = [], {}, 0
    try:
        for cad in ("ceis", "cnep"):
            rows = None
            for k in range(10):  # o arquivo do dia sai à noite: volta até 10 dias
                d = (agora().date() - timedelta(days=k)).strftime("%Y%m%d")
                r = requests.get(URL_SANCOES.format(cad, d), headers=UA, timeout=180)
                if r.status_code == 200 and r.content[:2] == b"PK":
                    z = zipfile.ZipFile(io.BytesIO(r.content))
                    nome = z.namelist()[0]
                    rows = list(csv.DictReader(
                        io.TextIOWrapper(z.open(nome), encoding="latin1"), delimiter=";"))
                    arquivos[cad.upper()] = d
                    break
            if rows is None:
                raise RuntimeError(f"{cad.upper()}: nenhum arquivo nos últimos 10 dias")
            linhas += len(rows)
            for r in rows:
                doc = dig(r.get("CPF OU CNPJ DO SANCIONADO"))
                if len(doc) != 14 or doc.startswith("000"):
                    continue  # pessoa física não entra: sem CPF, sem nome de sócio
                categoria = (r.get("CATEGORIA DA SANÇÃO") or "").strip()
                if not IMPEDE.search(categoria) or "incentivos" in categoria.lower():
                    continue  # multa/advertência/incentivos não impedem contratar
                fim = _iso_br(r.get("DATA FINAL SANÇÃO"))
                if fim and fim < f"{ano}-01-01":
                    continue
                sancoes.append({
                    "cnpj": doc,
                    "nome": sem_cpf(r.get("RAZÃO SOCIAL - CADASTRO RECEITA")
                                    or r.get("NOME DO SANCIONADO"))[:160],
                    "cadastro": cad.upper(), "categoria": categoria,
                    "inicio": _iso_br(r.get("DATA INÍCIO SANÇÃO")), "fim": fim,
                    "abrangencia": (r.get("ABRAGÊNCIA DA SANÇÃO")
                                    or r.get("ABRANGÊNCIA DA SANÇÃO") or "").strip() or None,
                    "orgaoSancionador": sem_cpf(r.get("ÓRGÃO SANCIONADOR"))[:160] or None,
                    "ufSancionador": (r.get("UF ÓRGÃO SANCIONADOR") or "").strip() or None,
                    "esferaSancionador": (r.get("ESFERA ÓRGÃO SANCIONADOR") or "").strip() or None,
                    "processo": (r.get("NÚMERO DO PROCESSO") or "").strip() or None})
        if linhas < 1000:
            raise RuntimeError(f"CEIS/CNEP com só {linhas} linhas — arquivo mantido")
    except Exception as e:
        if anterior and anterior.get("sancoes"):
            print(f"  sanções: {e} — arquivo anterior preservado", flush=True)
            return anterior
        saida = {"status": "não verificado", "motivo": str(e), "ano": ano,
                 "coletadoEm": agora().isoformat(timespec="seconds"),
                 "fuso": "America/Campo_Grande",
                 "fonte": "Portal da Transparência (CGU) — CEIS e CNEP", "sancoes": []}
        DADOS.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  sanções: não verificado ({e})", flush=True)
        return saida
    vistos, unicas = set(), []
    for s in sancoes:
        k = (s["cnpj"], s["cadastro"], s["categoria"], s["inicio"], s["fim"], s["processo"])
        if k not in vistos:
            vistos.add(k)
            unicas.append(s)
    saida = {"status": "coletado", "ano": ano,
             "coletadoEm": agora().isoformat(timespec="seconds"),
             "fuso": "America/Campo_Grande", "arquivos": arquivos,
             "linhasLidas": linhas,
             "fonte": "Portal da Transparência (CGU) — CEIS e CNEP",
             "nota": ("Só empresas (CNPJ) com sanção que impede contratar e vigência "
                      "alcançando o ano. Pessoa física sancionada não é gravada."),
             "sancoes": unicas}
    DADOS.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(saida, ensure_ascii=False, separators=(",", ":")),
                       encoding="utf-8")
    print(f"  sanções: {linhas} linhas lidas, {len(unicas)} sanções de empresas "
          f"impeditivas vigentes no ano ({arquivos})", flush=True)
    return saida


def main():
    ap = argparse.ArgumentParser(description="Coleta PNCP nacional em rodízio por UF")
    ap.add_argument("--ufs", help="ex.: RR,AP (padrão: rodízio pelas mais antigas)")
    ap.add_argument("--ano", type=int, default=agora().year)
    ap.add_argument("--desde", help="AAAA-MM-DD (padrão: 1º/1 do ano)")
    ap.add_argument("--ate", help="AAAA-MM-DD (padrão: hoje, ou 31/12 se ano passado)")
    ap.add_argument("--limite-paginas", type=int, default=0,
                    help="páginas de listagem por UF nesta rodada (0 = sem limite)")
    ap.add_argument("--minutos", type=float, default=50,
                    help="orçamento da rodada (padrão 50, uma rodada do Actions)")
    ap.add_argument("--limite-resultados", type=int, default=400,
                    help="compras com resultado lido por UF nesta rodada (0 = sem limite)")
    ap.add_argument("--piso-resultados", type=float, default=5000,
                    help="só lê resultado de compra homologada a partir deste valor")
    ap.add_argument("--max-itens-resultado", type=int, default=30,
                    help="compra com mais itens com resultado que isso fica sem "
                         "fornecedor lido, declarado (0 = sem limite)")
    ap.add_argument("--sem-resultados", action="store_true")
    ap.add_argument("--sancoes", action="store_true", help="também baixa CEIS/CNEP")
    ap.add_argument("--so-sancoes", action="store_true")
    args = ap.parse_args()

    inicio = time.time()
    prazo = inicio + args.minutos * 60 if args.minutos else None
    if args.sancoes or args.so_sancoes:
        baixar_sancoes(args.ano)
        if args.so_sancoes:
            print(pncp_limite.resumo())
            return
    ini_d = date.fromisoformat(args.desde) if args.desde else date(args.ano, 1, 1)
    fim_d = (date.fromisoformat(args.ate) if args.ate
             else min(agora().date(), date(args.ano, 12, 31)))
    ini, fim = ini_d.strftime("%Y%m%d"), fim_d.strftime("%Y%m%d")

    cob_caminho = DADOS / "cobertura.json"
    cobertura = carregar_json(cob_caminho, None) or cobertura_vazia(args.ano)
    for uf in UFS:
        cobertura["ufs"].setdefault(uf, cobertura_vazia(args.ano)["ufs"][uf])
    if args.ufs:
        fila = [u.strip().upper() for u in args.ufs.split(",") if u.strip()]
        invalidas = [u for u in fila if u not in UFS]
        if invalidas:
            raise SystemExit(f"UF inválida: {', '.join(invalidas)}")
    else:  # rodízio: nunca coletada primeiro, depois a coletada há mais tempo
        fila = sorted(UFS, key=lambda uf: cobertura["ufs"][uf].get("coletadoEm") or "")
    print(f"PNCP {args.ano} ({ini_d} a {fim_d}) — fila: {', '.join(fila)}", flush=True)
    tot_reg = tot_pag = feitas = 0
    for uf in fila:
        if prazo and time.time() > prazo:
            print(f"⏸ tempo da rodada esgotado ({args.minutos:g} min): {uf} e as "
                  "seguintes ficam para a próxima rodada", flush=True)
            break
        cob, stats = coletar_uf(uf, args, ini, fim, prazo)
        cobertura["ufs"][uf] = cob
        cobertura["geradoEm"] = agora().isoformat(timespec="seconds")
        cobertura["ano"] = args.ano
        DADOS.mkdir(parents=True, exist_ok=True)
        cob_caminho.write_text(json.dumps(cobertura, ensure_ascii=False, indent=1),
                               encoding="utf-8")
        tot_reg += stats["registros"]
        tot_pag += stats["paginas"]
        feitas += 1
    minutos = (time.time() - inicio) / 60
    print(f"✅ PNCP: {feitas} UF(s), {tot_reg} registros de listagem em {tot_pag} "
          f"páginas, {minutos:.1f} min "
          f"({tot_reg / minutos:.0f} registros/min de listagem)" if minutos else "")
    print(pncp_limite.resumo())


if __name__ == "__main__":
    main()
