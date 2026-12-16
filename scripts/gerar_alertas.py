#!/usr/bin/env python3
"""Cofre Aberto Brasil — alertas PNCP por regra objetiva (V1.1).

Lê dados/pncp/<UF>.json + cobertura.json + sancoes.json (coletar_pncp.py),
aplica as quatro regras abaixo e gera:
  dados/pncp/alertas.json          alertas priorizados, poucos e fortes
  site/alertas/index.html          cartões compartilháveis no layout do MS
  site/dados/alertas-pncp.csv      mesmo dado, sem CPF

Regras (sinal de atenção, nunca acusação; cada uma pode ter explicação legal
que só o processo mostra):
  dispensa_acima_teto   dispensa por valor (Lei 14.133/2021, art. 75, I ou II;
                        amparoLegal 18/19 no PNCP) com valor homologado — ou
                        estimado, declarado — igual ou acima do teto de 2026
                        (Decreto 12.807/2025: R$ 130.984,20 obra/engenharia/
                        manutenção de veículos; R$ 65.492,11 outros serviços
                        e compras; a lei admite dispensa por valor só abaixo
                        do teto). Consórcio público tem teto em dobro
                        (art. 75, §2º) e é tratado assim pelo nome do órgão;
                        autarquia/fundação agência executiva também tem o
                        dobro, mas o PNCP não a identifica — por isso o sinal
                        só é "forte" a partir do dobro do teto, quando nem o
                        §2º salva. Registro de preços (SRP) rebaixa para
                        "médio": o valor pode ser teto de ata, não compra.
                        Dispensa de outra hipótese (emergência etc.) não entra
                        nesta regra, qualquer que seja o valor.
  fracionamento         mesmo órgão + mesmo fornecedor (CNPJ) + mesmo ramo
                        de objeto, em dispensas por valor cada uma abaixo do
                        teto, somando igual ou acima dele no ano (art. 75,
                        §1º: o limite é pelo somatório anual da unidade
                        gestora no mesmo ramo). Exclui objetos com dispensa
                        própria conhecida (agricultura familiar/PNAE, locação
                        de imóvel, energia, água, telefonia, correios,
                        serviços bancários — precedente do Cofre Aberto MS).
  sancionada            fornecedor (CNPJ) com sanção impeditiva no CEIS/CNEP
                        (CGU) vigente na data do resultado da compra, com o
                        alcance da sanção declarado: "forte" quando a
                        abrangência alcança o órgão contratante, "médio"
                        quando vale só para outro ente/órgão (não impede
                        contratar ali, mas é histórico relevante). Sem a base
                        de sanções coletada, a regra fica "não verificado".
  inexigibilidade_serie mesmo fornecedor (CNPJ, natureza privada) vencendo
                        inexigibilidade em 5+ órgãos distintos no ano,
                        somando R$ 100 mil ou mais. Inexigibilidade é legal
                        quando não há competição possível (art. 74); a série
                        é o sinal, não cada contratação isolada. Serviço
                        público concedido sem alternativa (energia elétrica,
                        água/esgoto, telefonia, correios) fica fora: a
                        repetição ali é a concessão, não um sinal.

Corte declarado: no máximo 80 alertas por regra no arquivo/página, ordenados
por força do sinal e valor; a contagem detectada antes do corte fica no
resumo. Sem ranking de estado por quantidade de alerta. Fornecedor pessoa
física nunca é nomeado nem agrupado (sem nome, sem CPF). Ausência de alerta
numa UF não coletada é "não verificado", nunca zero. Datas em
America/Campo_Grande.
"""
import csv
import hashlib
import io
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from layout import esc, pagina  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DADOS = ROOT / "dados" / "pncp"
SITE = ROOT / "site"
TZ = ZoneInfo("America/Campo_Grande")
AGORA = datetime.now(TZ)

ANO_PADRAO = 2026
# Lei 14.133/2021, art. 75, I e II, valores de 2026 pelo Decreto 12.807/2025
# (em vigor desde 1º/1/2026; conferidos em 15/12/2026 e iguais aos já usados
# no Cofre Aberto MS). AmparoLegal do PNCP: 18 = art. 75, I; 19 = art. 75, II.
TETOS = {18: Decimal("130984.20"), 19: Decimal("65492.11")}
BASE_LEGAL = {18: "Lei 14.133/2021, art. 75, I (obras, serviços de engenharia e "
                  "manutenção de veículos), valor de 2026 pelo Decreto 12.807/2025",
              19: "Lei 14.133/2021, art. 75, II (outros serviços e compras), "
                  "valor de 2026 pelo Decreto 12.807/2025"}
MAX_POR_REGRA = 80
INEXIG_MIN_ORGAOS, INEXIG_MIN_SOMA = 5, Decimal("100000")
SANCIONADA_MEDIO_MIN = Decimal("50000")  # sanção de outro ente só entra daí para cima
ROTULOS = {"dispensa_acima_teto": "Dispensa por valor acima do teto",
           "fracionamento": "Possível fracionamento de dispensa",
           "sancionada": "Empresa sancionada contratada durante a sanção",
           "inexigibilidade_serie": "Inexigibilidade em série"}
_CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}|\*{3}\.?\d{3}\.?\d{3}-?\*{2}")
_NOME_RESERVADO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)
_EXCECAO_OBJETO = re.compile(
    r"AGRICULTURA FAMILIAR|AGRICULTOR|PNAE|ALIMENTA[ÇC][AÃ]O ESCOLAR|\bPAA\b|"
    r"LOCA[ÇC][AÃ]O DE IM[OÓ]VE|ENERGIA EL[ÉE]TRICA|[ÁA]GUA E ESGOTO|"
    r"TELEFON|CORREIO|POSTA|BANC[AÁ]RI", re.I)
_RAMOS = [
    ("combustível e lubrificantes", r"COMBUST|DIESEL|GASOLINA|LUBRIFIC|ETANOL"),
    ("alimentação e gêneros", r"ALIMENT|MERENDA|G[ÊE]NEROS|CESTA|REFEI|LANCHE"),
    ("medicamentos e saúde", r"MEDICAMENT|FARMAC|HOSPITALAR|INSUMO.*SA[ÚU]DE|VACINA|ODONTOL"),
    ("obras e engenharia", r"OBRA|CONSTRU|REFORMA|ENGENHARIA|PAVIMENT|EDIFICA"),
    ("veículos e manutenção", r"VE[ÍI]CULO|MANUTEN[ÇC][AÃ]O.*(CARRO|FROTA)|PNEU|PE[ÇC]AS"),
    ("informática e sistemas", r"INFORM[ÁA]TICA|SOFTWARE|SISTEMA|COMPUTADOR|NOTEBOOK|IMPRESSORA|LICEN[ÇC]A DE USO"),
    ("limpeza e conservação", r"LIMPEZA|CONSERVA|HIGIENE|MATERIAL DE LIMPEZA"),
    ("transporte e locação de veículos", r"TRANSPORTE|LOCA[ÇC][AÃ]O DE VE[ÍI]CULO|FRETAMENTO|[ÔO]NIBUS"),
    ("material de expediente", r"EXPEDIENTE|PAPELARIA|MATERIAL DE ESCRIT[ÓO]RIO"),
    ("eventos e shows", r"SHOW|EVENTO|FESTA|APRESENTA[ÇC][AÃ]O ART[ÍI]STICA|SONORIZA"),
    ("consultoria e assessoria", r"CONSULTORIA|ASSESSORIA|ADVOCACIA|CONTABILIDADE|AUDITORIA"),
    ("vigilância e segurança", r"VIGIL[ÂA]NCIA|SEGURAN[ÇC]A PATRIMONIAL|PORTARIA"),
]


def dec(v):
    return None if v is None else Decimal(str(v)).quantize(Decimal("0.01"))


def brl(v):
    if v is None:
        return "não verificado"
    return "R$ " + f"{Decimal(str(v)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def norm(t):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFD", str(t or ""))
                  .encode("ascii", "ignore").decode().upper()).strip()


def ramo_objeto(objeto, amparo):
    o = norm(objeto)
    for nome, padrao in _RAMOS:
        if re.search(padrao, o):
            return nome
    return "obras e engenharia (amparo art. 75, I)" if amparo == 18 else "outros serviços e compras"


def teto_aplicavel(compra):
    """(teto, teto_base, dobro_por_consorcio) ou None fora da dispensa por valor."""
    base = TETOS.get(compra.get("amparoCodigo"))
    if compra.get("modalidadeId") != 8 or base is None:
        return None
    dobro = "CONSORCIO" in norm(compra.get("orgao"))
    return (base * 2 if dobro else base), base, dobro


def _id(regra, *partes):
    return hashlib.sha1("|".join([regra] + [str(p) for p in partes]).encode()).hexdigest()[:12]


def _fornecedor_publico(f):
    if not f:
        return None
    return {"nome": f.get("nome"), "cnpj": f.get("cnpj"),
            "pessoaFisica": bool(f.get("pessoaFisica"))}


def _base_alerta(regra, compra, valor, forca, detalhe):
    return {"id": None, "regra": regra, "rotulo": ROTULOS[regra], "forca": forca,
            "orgao": compra.get("orgao"), "cnpjOrgao": compra.get("cnpjOrgao"),
            "municipio": compra.get("municipio"), "uf": compra.get("uf"),
            "esfera": compra.get("esfera"), "fornecedor": None,
            "valor": float(valor), "data": compra.get("publicacao"),
            "periodo": None, "objeto": compra.get("objeto"),
            "link": compra.get("link"), "fonte": "PNCP (Portal Nacional de Contratações Públicas)",
            "detalhe": detalhe, "exemplos": []}


def _cancelada(c):
    return bool(re.search(r"CANCELAD|REVOGAD|ANULAD", norm(c.get("situacao"))))


def regra_dispensa_acima_teto(compras, ano):
    alertas = []
    for c in compras:
        t = teto_aplicavel(c)
        if not t or _cancelada(c):
            continue
        teto, base, dobro = t
        homologado, estimado = dec(c.get("valorHomologado")), dec(c.get("valorEstimado"))
        valor, campo = (homologado, "homologado") if homologado is not None else (estimado, "estimado")
        if valor is None or valor < teto:  # a lei admite dispensa por valor só abaixo do teto
            continue
        forte = valor >= base * 2 and not c.get("srp")
        detalhe = (f"Dispensa por valor de {brl(valor)} ({campo}), igual ou acima do teto de "
                   f"{brl(teto)}" + (" (dobro do art. 75, §2º, consórcio público)" if dobro else "")
                   + f". {BASE_LEGAL[c['amparoCodigo']]}. Pode haver erro de amparo no PNCP"
                   + (", teto de ata de registro de preços" if c.get("srp") else "")
                   + ("" if forte else ", ou agência executiva com teto em dobro (art. 75, §2º), "
                      "que o PNCP não identifica")
                   + " — só o processo mostra; vale pedir pela Lei de Acesso à Informação.")
        a = _base_alerta("dispensa_acima_teto", c, valor, "forte" if forte else "médio", detalhe)
        a["id"] = _id("dispensa_acima_teto", c.get("id"))
        a["teto"] = float(teto)
        a["baseLegal"] = BASE_LEGAL[c["amparoCodigo"]]
        a["valorEstimado"] = float(estimado) if estimado is not None else None
        a["valorHomologado"] = float(homologado) if homologado is not None else None
        a["valorUsado"] = campo
        forn = [f for f in c.get("fornecedores") or []]
        if forn:
            a["fornecedor"] = _fornecedor_publico(max(forn, key=lambda f: f.get("valor") or 0))
        else:
            a["fornecedor"] = {"nome": "não verificado (resultado ainda não lido)",
                               "cnpj": None, "pessoaFisica": False}
        alertas.append(a)
    return alertas


def regra_fracionamento(compras, ano):
    grupos = {}
    for c in compras:
        t = teto_aplicavel(c)
        if not t or _cancelada(c) or _EXCECAO_OBJETO.search(c.get("objeto") or ""):
            continue
        teto, base, dobro = t
        for f in c.get("fornecedores") or []:
            if not f.get("cnpj") or f.get("pessoaFisica"):
                continue  # PF nunca é agrupada nem nomeada
            v = dec(f.get("valor"))
            if v is None or v <= 0 or v >= teto:
                continue  # cada dispensa abaixo do teto; acima é a regra do teto
            chave = (c.get("cnpjOrgao"), f["cnpj"], ramo_objeto(c.get("objeto"), c.get("amparoCodigo")),
                     c.get("amparoCodigo"))
            g = grupos.setdefault(chave, {"compra": c, "fornecedor": f, "teto": teto,
                                          "base": base, "itens": []})
            g["itens"].append({"valor": v, "data": f.get("dataResultado") or c.get("publicacao"),
                               "link": c.get("link"), "objeto": (c.get("objeto") or "")[:160],
                               "numero": c.get("numero")})
    alertas = []
    for (cnpj_orgao, cnpj_forn, ramo, amparo), g in grupos.items():
        soma = sum(i["valor"] for i in g["itens"])
        if len(g["itens"]) < 2 or soma < g["teto"]:
            continue
        c = g["compra"]
        forte = len(g["itens"]) >= 3 and soma >= g["teto"] * 2
        datas = sorted(i["data"] for i in g["itens"] if i["data"])
        detalhe = (f"Em {ano}, o órgão contratou a mesma empresa por dispensa por valor em "
                   f"{len(g['itens'])} processos do ramo \"{ramo}\". Cada um ficou abaixo do "
                   f"teto de {brl(g['teto'])}, mas juntos somam {brl(soma)}. O limite da "
                   "dispensa por valor é pelo somatório anual da unidade gestora no mesmo "
                   "ramo de atividade (Lei 14.133/2021, art. 75, §1º); dividir uma compra "
                   "que poderia ser uma só é o padrão chamado de fracionamento. Pode haver "
                   "explicação — objetos diferentes dentro do ramo, demandas imprevisíveis — "
                   "que só os processos mostram.")
        a = _base_alerta("fracionamento", c, soma, "forte" if forte else "médio", detalhe)
        a["id"] = _id("fracionamento", cnpj_orgao, cnpj_forn, ramo, amparo)
        a["fornecedor"] = _fornecedor_publico(g["fornecedor"])
        a["teto"] = float(g["teto"])
        a["baseLegal"] = BASE_LEGAL[amparo] + "; somatório anual: art. 75, §1º"
        a["ramo"] = ramo
        a["quantidade"] = len(g["itens"])
        a["data"] = datas[-1] if datas else None
        a["periodo"] = f"{ano} ({datas[0]} a {datas[-1]})" if datas else str(ano)
        a["exemplos"] = [{"valor": float(i["valor"]), "data": i["data"], "link": i["link"],
                          "objeto": i["objeto"], "numero": i["numero"]}
                         for i in sorted(g["itens"], key=lambda i: -i["valor"])[:6]]
        alertas.append(a)
    return alertas


_ESFERA_NOME = {"M": "MUNICIPAL", "E": "ESTADUAL", "F": "FEDERAL"}


def _poder_do_nome(nome):
    n = norm(nome)
    if re.search(r"TRIBUNAL|JUSTICA|MINISTERIO PUBLICO|DEFENSORIA|VARA", n):
        return "J"
    if re.search(r"ASSEMBLEIA|CAMARA|SENADO", n):
        return "L"
    return "E"


def alcance_sancao(sancao, compra):
    """(força, explicação) — a sanção alcança este órgão contratante?"""
    ab = norm(sancao.get("abrangencia"))
    esf_s = norm(sancao.get("esferaSancionador"))
    uf_s = norm(sancao.get("ufSancionador"))
    org_s = norm(sancao.get("orgaoSancionador"))
    esf_c = _ESFERA_NOME.get(compra.get("esfera") or "", "")
    if "TODAS AS ESFERAS" in ab:
        return "forte", "a abrangência declarada vale para todas as esferas"
    if "INIDONEIDADE" in norm(sancao.get("categoria")) and ab in ("", "SEM INFORMACAO"):
        return "forte", ("declaração de inidoneidade sem abrangência informada; "
                         "pela lei ela alcança toda a Administração")
    if ab in ("", "SEM INFORMACAO"):
        return "médio", "a abrangência da sanção não foi informada na fonte"
    if "ORGAO SANCIONADOR" in ab and "ESFERA" not in ab and "PODER" not in ab:
        if org_s and (org_s in norm(compra.get("orgao")) or norm(compra.get("orgao")) in org_s):
            return "forte", "a sanção vale no órgão sancionador, que é o próprio contratante"
        return "médio", "a sanção vale só no órgão sancionador, não neste contratante"
    if esf_s and esf_s == esf_c and (esf_c == "FEDERAL" or uf_s == norm(compra.get("uf"))):
        if "TODOS OS PODERES" in ab:
            return "forte", "a sanção vale em todos os Poderes da esfera do contratante"
        if "PODER" in ab and _poder_do_nome(sancao.get("orgaoSancionador")) != (compra.get("poder") or "E"):
            return "médio", ("a sanção vale na esfera e no Poder do órgão sancionador, "
                             "que é outro Poder")
        return "forte", "a sanção vale na mesma esfera (e UF) do contratante"
    return "médio", "a sanção foi aplicada por outro ente/órgão e não alcança este contratante"


def regra_sancionada(compras, sancoes, ano):
    """Devolve (alertas, motivo_não_verificado|None)."""
    if not sancoes or sancoes.get("status") != "coletado":
        motivo = (sancoes or {}).get("motivo") or "base CEIS/CNEP ainda não coletada"
        return [], f"regra de empresa sancionada não verificada: {motivo}"
    por_cnpj = defaultdict(list)
    for s in sancoes.get("sancoes") or []:
        if "INCENTIVOS" in norm(s.get("categoria")):
            continue  # proibição de incentivos não impede contratar
        por_cnpj[s["cnpj"]].append(s)
    grupos = {}
    for c in compras:
        if _cancelada(c):
            continue
        for f in c.get("fornecedores") or []:
            if not f.get("cnpj") or f.get("pessoaFisica"):
                continue
            for s in por_cnpj.get(f["cnpj"], []):
                data = f.get("dataResultado") or c.get("publicacao")
                if not data or not s.get("inicio"):
                    continue  # sem data não se afirma vigência
                if data < s["inicio"] or (s.get("fim") and data > s["fim"]):
                    continue
                forca, alcance = alcance_sancao(s, c)
                chave = (f["cnpj"], c.get("cnpjOrgao"), s.get("cadastro"),
                         s.get("categoria"), s.get("inicio"), s.get("processo"))
                g = grupos.setdefault(chave, {"compra": c, "fornecedor": f, "sancao": s,
                                              "forca": forca, "alcance": alcance, "itens": []})
                if forca == "forte":
                    g["forca"], g["alcance"] = forca, alcance
                g["itens"].append({"valor": dec(f.get("valor")) or Decimal(0), "data": data,
                                   "link": c.get("link"), "objeto": (c.get("objeto") or "")[:160],
                                   "modalidade": c.get("modalidade")})
    alertas = []
    for chave, g in grupos.items():
        soma = sum(i["valor"] for i in g["itens"])
        if g["forca"] == "médio" and soma < SANCIONADA_MEDIO_MIN:
            continue  # corte declarado: outro ente só entra a partir de R$ 50 mil
        c, s = g["compra"], g["sancao"]
        datas = sorted(i["data"] for i in g["itens"])
        detalhe = (f"A empresa consta no {s.get('cadastro')} (CGU): {s.get('categoria')}, "
                   f"aplicada por {s.get('orgaoSancionador') or 'órgão não informado'} "
                   f"({s.get('ufSancionador') or 'UF não informada'}), de {s.get('inicio')} a "
                   f"{s.get('fim') or 'sem prazo final declarado'}; abrangência declarada: "
                   f"{s.get('abrangencia') or 'não informada'} — {g['alcance']}. "
                   f"Contratada em {len(g['itens'])} compra(s) somando {brl(soma)} com "
                   "resultado dentro do período da sanção. Pode haver decisão judicial "
                   "suspendendo a punição — confira no Portal da Transparência.")
        a = _base_alerta("sancionada", c, soma, g["forca"], detalhe)
        a["id"] = _id("sancionada", *chave)
        a["fornecedor"] = _fornecedor_publico(g["fornecedor"])
        a["sancao"] = {k: s.get(k) for k in ("cadastro", "categoria", "inicio", "fim",
                                             "abrangencia", "orgaoSancionador",
                                             "ufSancionador", "esferaSancionador", "processo")}
        a["alcance"] = g["alcance"]
        a["quantidade"] = len(g["itens"])
        a["data"] = datas[-1]
        a["periodo"] = f"{ano} ({datas[0]} a {datas[-1]})"
        a["exemplos"] = [{"valor": float(i["valor"]), "data": i["data"], "link": i["link"],
                          "objeto": i["objeto"], "modalidade": i["modalidade"]}
                         for i in sorted(g["itens"], key=lambda i: -i["valor"])[:6]]
        alertas.append(a)
    return alertas, None


_NATUREZA_PUBLICA = re.compile(
    r"ORGAO PUBLICO|AUTARQUIA|FUNDACAO PUBLICA|EMPRESA PUBLICA|ECONOMIA MISTA|"
    r"MUNICIPIO|ESTADO OU DISTRITO|UNIAO", re.I)


_EXCECAO_INEXIG = re.compile(
    r"ENERGIA EL[ÉE]TRICA|FORNECIMENTO DE ENERGIA|[ÁA]GUA E ESGOTO|SANEAMENTO|"
    r"TELEFON|CORREIO|POSTA", re.I)


def regra_inexigibilidade_serie(compras, ano):
    grupos = {}
    for c in compras:
        if c.get("modalidadeId") != 9 or _cancelada(c) or _EXCECAO_INEXIG.search(c.get("objeto") or ""):
            continue
        for f in c.get("fornecedores") or []:
            if not f.get("cnpj") or f.get("pessoaFisica"):
                continue
            if _NATUREZA_PUBLICA.search(norm(f.get("natureza"))):
                continue  # fornecedor público (imprensa oficial etc.) fora da série
            v = dec(f.get("valor"))
            if v is None or v <= 0:
                continue
            g = grupos.setdefault(f["cnpj"], {"fornecedor": f, "orgaos": {}, "itens": [],
                                              "nomes": Counter()})
            g["nomes"][f.get("nome")] += 1
            g["orgaos"][c.get("cnpjOrgao")] = c
            g["itens"].append({"valor": v, "data": f.get("dataResultado") or c.get("publicacao"),
                               "link": c.get("link"), "orgao": c.get("orgao"),
                               "municipio": c.get("municipio"), "uf": c.get("uf"),
                               "amparo": c.get("amparo"), "objeto": (c.get("objeto") or "")[:160]})
    alertas = []
    for cnpj, g in grupos.items():
        soma = sum(i["valor"] for i in g["itens"])
        n_orgaos = len(g["orgaos"])
        if n_orgaos < INEXIG_MIN_ORGAOS or soma < INEXIG_MIN_SOMA:
            continue
        forte = n_orgaos >= 10 or soma >= Decimal("1000000")
        ufs = sorted({i["uf"] for i in g["itens"] if i["uf"]})
        datas = sorted(i["data"] for i in g["itens"] if i["data"])
        amparos = Counter((i["amparo"] or "amparo não informado")[:90] for i in g["itens"])
        detalhe = (f"Em {ano}, a empresa venceu inexigibilidade (contratação sem competição, "
                   f"Lei 14.133/2021, art. 74) em {n_orgaos} órgãos distintos "
                   f"({len(g['itens'])} compras, {', '.join(ufs)}), somando {brl(soma)}. "
                   "Inexigibilidade é legal quando a competição é inviável; a repetição em "
                   "muitos órgãos é o sinal de atenção — pode ser fornecedor exclusivo "
                   "legítimo, e só cada processo confirma. Amparos declarados: "
                   + "; ".join(f"{a} ({n})" for a, n in amparos.most_common(3)) + ".")
        c0 = next(iter(g["orgaos"].values()))
        a = _base_alerta("inexigibilidade_serie", c0, soma, "forte" if forte else "médio", detalhe)
        a["id"] = _id("inexigibilidade_serie", cnpj)
        a["orgao"] = f"{n_orgaos} órgãos distintos"
        a["cnpjOrgao"] = None
        a["municipio"] = None
        a["esfera"] = None
        a["objeto"] = None
        a["link"] = None
        a["uf"] = ", ".join(ufs)
        a["fornecedor"] = {"nome": g["nomes"].most_common(1)[0][0], "cnpj": cnpj,
                           "pessoaFisica": False}
        a["quantidade"] = len(g["itens"])
        a["orgaosDistintos"] = n_orgaos
        a["data"] = datas[-1] if datas else None
        a["periodo"] = f"{ano} ({datas[0]} a {datas[-1]})" if datas else str(ano)
        a["exemplos"] = [{"valor": float(i["valor"]), "data": i["data"], "link": i["link"],
                          "orgao": i["orgao"], "municipio": i["municipio"], "uf": i["uf"],
                          "objeto": i["objeto"]}
                         for i in sorted(g["itens"], key=lambda i: -i["valor"])[:6]]
        alertas.append(a)
    return alertas


def gerar_alertas(compras, sancoes, ano=ANO_PADRAO):
    """(alertas_publicados, contagem_detectada_por_regra, não_verificados)."""
    nao_verificados = []
    sancionada, motivo = regra_sancionada(compras, sancoes, ano)
    if motivo:
        nao_verificados.append(motivo)
    por_regra = {"dispensa_acima_teto": regra_dispensa_acima_teto(compras, ano),
                 "fracionamento": regra_fracionamento(compras, ano),
                 "sancionada": sancionada,
                 "inexigibilidade_serie": regra_inexigibilidade_serie(compras, ano)}
    contagem = {r: len(v) for r, v in por_regra.items()}
    publicados = []
    for regra, lista in por_regra.items():
        lista.sort(key=lambda a: (a["forca"] != "forte", -a["valor"]))
        publicados += lista[:MAX_POR_REGRA]
    publicados.sort(key=lambda a: (a["forca"] != "forte", -a["valor"]))
    return publicados, contagem, nao_verificados


# ── Geração dos arquivos ───────────────────────────────────────────────────
def carregar_json(caminho, padrao=None):
    try:
        return json.load(open(caminho, encoding="utf-8"))
    except Exception:
        return padrao


def conferir_texto(texto, onde):
    if _CPF.search(texto):
        raise SystemExit(f"CPF encontrado em {onde}; geração abortada")
    if _NOME_RESERVADO.search(texto):
        raise SystemExit(f"nome reservado encontrado em {onde}; geração abortada")


def data_br(iso):
    p = str(iso or "")[:10].split("-")
    return f"{p[2]}/{p[1]}/{p[0]}" if len(p) == 3 else (iso or "não verificado")


def cnpj_fmt(cnpj):
    d = re.sub(r"\D", "", cnpj or "")
    return (f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else "")


def cartao(a, coleta):
    f = a.get("fornecedor") or {}
    forn = esc(f.get("nome") or "não verificado")
    if f.get("cnpj"):
        forn += f" · CNPJ {esc(cnpj_fmt(f['cnpj']))}"
    local = esc(a.get("orgao") or "")
    if a.get("municipio"):
        local += f" — {esc(a['municipio'])}/{esc(a.get('uf') or '')}"
    elif a.get("uf"):
        local += f" — {esc(a['uf'])}"
    exemplos = ""
    if a.get("exemplos"):
        itens = "".join(
            f'<li>{esc(data_br(e.get("data")))} · <b>{esc(brl(e.get("valor")))}</b>'
            + (f' · {esc(e.get("orgao"))}' if e.get("orgao") else "")
            + (f' ({esc(e.get("municipio"))}/{esc(e.get("uf"))})' if e.get("municipio") else "")
            + (f' — {esc(e.get("objeto"))}' if e.get("objeto") else "")
            + (f' <a href="{esc(e["link"])}" target="_blank" rel="noopener">PNCP</a>'
               if e.get("link") else "")
            + "</li>" for e in a["exemplos"])
        exemplos = f'<ul class="lista">{itens}</ul>'
    return f"""<article class="cartao" id="alerta-{esc(a['id'])}">
<div class="rot">{esc(a['rotulo'])} · sinal {esc(a['forca'])} · <a href="#alerta-{esc(a['id'])}">link direto</a></div>
<div class="num">{esc(brl(a['valor']))}</div>
<p><b>{local}</b><br>Fornecedor: {forn}<br>
Data: {esc(data_br(a.get('data')))}{(' · período ' + esc(a['periodo'])) if a.get('periodo') else ''}</p>
{('<p>' + esc(a['objeto']) + '</p>') if a.get('objeto') else ''}
<p class="nota">{esc(a['detalhe'])}</p>
{exemplos}
<p class="meta">Fonte: {esc(a['fonte'])}{(' · <a href="' + esc(a['link']) + '" target="_blank" rel="noopener">ver no PNCP</a>') if a.get('link') else ''}
· coleta {esc(coleta)} (America/Campo_Grande)</p>
</article>"""


def pagina_alertas(alertas, contagem, nao_verificados, cobertura, coleta, ano):
    ufs = (cobertura or {}).get("ufs") or {}
    coletadas = [uf for uf, c in ufs.items() if c.get("status") in ("coletado", "parcial")]
    linhas_cob = ""
    for uf in sorted(ufs):
        c = ufs[uf]
        res = c.get("resultados") or {}
        meses = c.get("meses") or {}
        linhas_cob += (f"<tr><td>{esc(uf)}</td><td>{esc(c.get('status') or 'não coletado')}</td>"
                       f"<td>{esc(meses.get('completos', '—'))}/{esc(meses.get('esperados', '—'))}</td>"
                       f"<td class=\"valor\">{esc(c.get('comprasGravadas', '—'))}</td>"
                       f"<td>{esc(res.get('comFornecedorLido', '—'))}/{esc(res.get('homologadas', '—'))}</td>"
                       f"<td>{esc(c.get('falta') or '—')}</td></tr>")
    if alertas:
        secoes = ""
        for regra in ROTULOS:
            da_regra = [a for a in alertas if a["regra"] == regra]
            if not da_regra:
                continue
            secoes += (f"<h2>{esc(ROTULOS[regra])} ({len(da_regra)} de "
                       f"{contagem.get(regra, 0)} detectados)</h2>"
                       f"<div class=\"grade\">{''.join(cartao(a, coleta) for a in da_regra)}</div>")
    else:
        secoes = ("<div class=\"aviso\">Nenhum alerta forte foi detectado na amostra já "
                  "coletada. Isso não significa que não exista contratação fora da regra: "
                  "a cobertura abaixo mostra o que já foi coletado e o que falta — UF não "
                  "coletada é \"não verificado\", nunca zero.</div>")
    nv = "".join(f"<li>{esc(x)}</li>" for x in nao_verificados)
    corpo = f"""<p class="meta">Fiscalização · PNCP · {ano}</p>
<h1>Alertas de contratação direta</h1>
<p>Sinais de atenção por regra objetiva sobre dispensas e inexigibilidades publicadas no
Portal Nacional de Contratações Públicas (PNCP). Sinal de atenção não é acusação: cada caso
pode ter explicação legal que só o processo mostra. A regra, o valor, a fonte e a data estão
em cada cartão, para conferir um a um no PNCP.</p>
<p class="cota"><b>{len(alertas)}</b> alertas publicados · cobertura em
<b>{len(coletadas)} de 27</b> UFs · coleta {esc(coleta)} (America/Campo_Grande)</p>
{secoes}
<h2>Regra e método</h2>
<ul class="lista">
<li><b>Dispensa acima do teto:</b> dispensa por valor (Lei 14.133/2021, art. 75, I ou II)
igual ou acima do teto de {ano} — {esc(brl(TETOS[18]))} para obras, serviços de engenharia e
manutenção de veículos e {esc(brl(TETOS[19]))} para outros serviços e compras (Decreto
12.807/2025). Consórcio público tem teto em dobro; o sinal só é forte a partir do dobro,
quando nem agência executiva (art. 75, §2º) explica. Dispensa de outra hipótese, como
emergência, não entra nesta regra.</li>
<li><b>Possível fracionamento:</b> mesmo órgão, mesmo fornecedor e mesmo ramo de objeto em
dispensas por valor cada uma abaixo do teto, somando igual ou acima dele no ano (o limite é
pelo somatório anual, art. 75, §1º). Objetos com dispensa própria conhecida ficam fora.</li>
<li><b>Empresa sancionada:</b> fornecedor com sanção impeditiva no CEIS/CNEP (CGU) vigente
na data do resultado, com o alcance da sanção declarado no cartão. Sanção de outro ente só
entra a partir de {esc(brl(SANCIONADA_MEDIO_MIN))}.</li>
<li><b>Inexigibilidade em série:</b> mesmo fornecedor privado vencendo inexigibilidade em
{INEXIG_MIN_ORGAOS} ou mais órgãos distintos no ano, somando {esc(brl(INEXIG_MIN_SOMA))} ou mais.</li>
<li><b>Corte:</b> no máximo {MAX_POR_REGRA} alertas por regra, por força do sinal e valor; a
contagem detectada antes do corte aparece no título de cada seção. Sem ranking de estado por
quantidade de alerta.</li>
<li>Fornecedor pessoa física nunca é nomeado nem agrupado, e nenhum CPF é publicado. PNCP sem
registro localizado não prova que não houve contratação.</li>
{nv}
</ul>
<h2>Cobertura PNCP por UF</h2>
<p>O que já coletou × o que falta. A coleta anda em rodízio por UF, mês a mês; resultado
(fornecedor) é lido em ordem de prioridade para os alertas, então parte das compras
homologadas ainda pode estar sem fornecedor lido — declarado abaixo, nunca vendido como
completo.</p>
<div class="rolagem"><table><tr><th>UF</th><th>Status</th><th>Meses completos</th>
<th class="valor">Compras gravadas</th><th>Resultados lidos/homologadas</th><th>O que falta</th></tr>
{linhas_cob}</table></div>
<p><a href="../dados/alertas-pncp.csv">Baixar os alertas em CSV</a> (dados compilados em
CC BY 4.0, com citação da fonte).</p>"""
    rodape = (f"Fonte: PNCP (Portal Nacional de Contratações Públicas) e Portal da "
              f"Transparência (CGU) — CEIS/CNEP. Coleta {esc(coleta)} (America/Campo_Grande), "
              "conferência na fonte oficial, divergência visível sem tolerância.")
    return pagina("Alertas de contratação direta", corpo, rodape,
                  prefixo="../", ativo="alertas")


def gravar_csv(alertas, coleta, ano):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "regra", "rotulo", "forca_sinal", "orgao", "cnpj_orgao", "municipio",
                "uf", "esfera", "fornecedor", "cnpj_fornecedor", "valor", "data", "periodo",
                "quantidade", "teto", "base_legal", "objeto", "detalhe", "link_pncp",
                "fonte", "coleta_em"])
    for a in alertas:
        f = a.get("fornecedor") or {}
        w.writerow([a["id"], a["regra"], a["rotulo"], a["forca"], a.get("orgao") or "",
                    a.get("cnpjOrgao") or "", a.get("municipio") or "", a.get("uf") or "",
                    a.get("esfera") or "", f.get("nome") or "", f.get("cnpj") or "",
                    f"{a['valor']:.2f}", a.get("data") or "", a.get("periodo") or "",
                    a.get("quantidade") or "", f"{a['teto']:.2f}" if a.get("teto") else "",
                    a.get("baseLegal") or "", a.get("objeto") or "", a["detalhe"],
                    a.get("link") or "", a["fonte"], coleta])
    texto = buf.getvalue()
    conferir_texto(texto, "alertas-pncp.csv")
    destino = SITE / "dados" / "alertas-pncp.csv"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    return destino


def main():
    compras, coletas = [], []
    for caminho in sorted(DADOS.glob("??.json")):
        j = carregar_json(caminho, {}) or {}
        compras += j.get("compras") or []
        if j.get("coletadoEm"):
            coletas.append(j["coletadoEm"])
    cobertura = carregar_json(DADOS / "cobertura.json", {}) or {}
    sancoes = carregar_json(DADOS / "sancoes.json", None)
    ano = cobertura.get("ano") or ANO_PADRAO
    coleta = max(coletas)[:10] if coletas else AGORA.date().isoformat()
    alertas, contagem, nao_verificados = gerar_alertas(compras, sancoes, ano)
    publicados = {r: sum(1 for a in alertas if a["regra"] == r) for r in ROTULOS}
    saida = {"geradoEm": AGORA.isoformat(timespec="seconds"), "fuso": "America/Campo_Grande",
             "ano": ano, "coletaAte": coleta,
             "fonte": "PNCP (Portal Nacional de Contratações Públicas); sanções: Portal da "
                      "Transparência (CGU) — CEIS/CNEP",
             "metodo": {"tetos2026": {str(k): float(v) for k, v in TETOS.items()},
                        "baseLegal": {str(k): v for k, v in BASE_LEGAL.items()},
                        "cortePorRegra": MAX_POR_REGRA,
                        "inexigibilidadeSerie": {"minOrgaos": INEXIG_MIN_ORGAOS,
                                                 "minSoma": float(INEXIG_MIN_SOMA)},
                        "sancionadaOutroEnteMin": float(SANCIONADA_MEDIO_MIN),
                        "nota": ("Sinal de atenção por regra objetiva, nunca acusação. "
                                 "Cobertura parcial declarada em cobertura.json; ausência "
                                 "de alerta em UF não coletada é 'não verificado'.")},
             "comprasAnalisadas": len(compras),
             "detectadosPorRegra": contagem, "publicadosPorRegra": publicados,
             "naoVerificado": nao_verificados,
             "coberturaUfs": {uf: {"status": c.get("status"), "completo": c.get("completo"),
                                   "falta": c.get("falta")}
                              for uf, c in sorted((cobertura.get("ufs") or {}).items())},
             "alertas": alertas}
    texto_json = json.dumps(saida, ensure_ascii=False, indent=1)
    conferir_texto(texto_json, "alertas.json")
    DADOS.mkdir(parents=True, exist_ok=True)
    (DADOS / "alertas.json").write_text(texto_json, encoding="utf-8")
    html = pagina_alertas(alertas, contagem, nao_verificados, cobertura,
                          data_br(coleta), ano)
    conferir_texto(html, "site/alertas/index.html")
    destino = SITE / "alertas" / "index.html"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(html, encoding="utf-8")
    gravar_csv(alertas, coleta, ano)
    print(f"✅ alertas PNCP: {len(compras)} compras analisadas; detectados {contagem}; "
          f"publicados {publicados}"
          + (f"; não verificado: {nao_verificados}" if nao_verificados else ""))


if __name__ == "__main__":
    main()
