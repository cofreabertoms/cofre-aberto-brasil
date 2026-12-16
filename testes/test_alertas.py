#!/usr/bin/env python3
"""Teste offline das regras de alerta PNCP (scripts/gerar_alertas.py).

Casos sintéticos, sem rede e sem dado real: fronteira do teto e centavo
(a lei admite dispensa por valor só abaixo do teto), teto em dobro de
consórcio, dispensa de outra hipótese fora da regra, fracionamento com
soma na fronteira, exceção de agricultura familiar, pessoa física nunca
agrupada/nomeada, sanção vigente × vencida × alcance (mesma esfera, outro
ente, só órgão sancionador), base de sanções ausente = não verificado,
inexigibilidade em série no limiar e fornecedor público fora.

Uso: python3 testes/test_alertas.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import gerar_alertas as ga  # noqa: E402

FALHAS = []


def confere(nome, cond):
    print(("ok  " if cond else "FALHA ") + nome)
    if not cond:
        FALHAS.append(nome)


def compra(**kw):
    c = {"id": kw.pop("id", "00000000000100-1-000001/2026"), "uf": "RR",
         "municipio": "Boa Vista", "orgao": "PREFEITURA EXEMPLO",
         "cnpjOrgao": "00000000000100", "esfera": "M", "poder": "E",
         "modalidade": "Dispensa", "modalidadeId": 8, "amparoCodigo": 19,
         "amparo": "Dispensa por valor", "objeto": "material de expediente",
         "valorEstimado": None, "valorHomologado": None,
         "situacao": "Homologada", "publicacao": "2026-03-10", "srp": False,
         "link": "https://pncp.gov.br/app/editais/00000000000100/2026/1",
         "fornecedores": None}
    c.update(kw)
    return c


def forn(valor, cnpj="11111111000111", nome="EMPRESA EXEMPLO LTDA", data="2026-03-12",
         natureza="Sociedade Empresária Limitada"):
    return {"nome": nome, "cnpj": cnpj, "pessoaFisica": False, "natureza": natureza,
            "valor": valor, "itens": 1, "dataResultado": data}


TETO = 65492.11
# ── dispensa acima do teto: fronteira e centavo ──
casos = [compra(id=f"c{v}", valorHomologado=v)
         for v in (TETO - 0.01, TETO, TETO + 0.01)]
a = ga.regra_dispensa_acima_teto(casos, 2026)
confere("teto-0,01 não alerta; teto e teto+0,01 alertam", len(a) == 2)
confere("valor no teto é sinal médio (agência executiva pode explicar)",
        all(x["forca"] == "médio" for x in a))
a = ga.regra_dispensa_acima_teto([compra(valorHomologado=TETO * 2)], 2026)
confere("dobro do teto é sinal forte", len(a) == 1 and a[0]["forca"] == "forte")
a = ga.regra_dispensa_acima_teto(
    [compra(orgao="CONSORCIO PUBLICO EXEMPLO", valorHomologado=TETO * 2 - 0.01)], 2026)
confere("consórcio: abaixo do dobro não alerta", len(a) == 0)
a = ga.regra_dispensa_acima_teto(
    [compra(orgao="CONSORCIO PUBLICO EXEMPLO", valorHomologado=TETO * 2)], 2026)
confere("consórcio: no dobro alerta forte", len(a) == 1 and a[0]["forca"] == "forte")
a = ga.regra_dispensa_acima_teto(
    [compra(amparoCodigo=38, valorHomologado=9_000_000)], 2026)  # emergência
confere("dispensa de outra hipótese não entra na regra do teto", len(a) == 0)
a = ga.regra_dispensa_acima_teto(
    [compra(amparoCodigo=18, valorHomologado=130984.20)], 2026)
confere("obra no teto do art. 75, I alerta com base legal",
        len(a) == 1 and "art. 75, I" in a[0]["baseLegal"] and a[0]["teto"] == 130984.20)
a = ga.regra_dispensa_acima_teto([compra(valorEstimado=TETO + 1)], 2026)
confere("sem homologado usa estimado, declarado",
        len(a) == 1 and a[0]["valorUsado"] == "estimado")
a = ga.regra_dispensa_acima_teto(
    [compra(valorHomologado=TETO * 3, situacao="Cancelada")], 2026)
confere("compra cancelada não alerta", len(a) == 0)
a = ga.regra_dispensa_acima_teto([compra(valorHomologado=TETO * 3, srp=True)], 2026)
confere("SRP rebaixa para médio", len(a) == 1 and a[0]["forca"] == "médio")

# ── fracionamento ──
def dispensas(valores, **kw):
    return [compra(id=f"f{i}", valorHomologado=v, fornecedores=[forn(v)], **kw)
            for i, v in enumerate(valores)]


a = ga.regra_fracionamento(dispensas([30000, 35492.11]), 2026)
confere("fracionamento: soma exatamente no teto alerta", len(a) == 1)
a = ga.regra_fracionamento(dispensas([30000, 35492.10]), 2026)
confere("fracionamento: soma um centavo abaixo não alerta", len(a) == 0)
a = ga.regra_fracionamento(dispensas([50000, 50000, 50000]), 2026)
confere("fracionamento: 3 dispensas somando 2x+ o teto é forte",
        len(a) == 1 and a[0]["forca"] == "forte" and a[0]["quantidade"] == 3)
a = ga.regra_fracionamento(dispensas([60000]), 2026)
confere("fracionamento: dispensa única não alerta", len(a) == 0)
a = ga.regra_fracionamento(
    dispensas([60000, 60000], objeto="gêneros da agricultura familiar para merenda escolar"), 2026)
confere("fracionamento: agricultura familiar/PNAE fora", len(a) == 0)
pf = [{"nome": "pessoa física", "cnpj": None, "pessoaFisica": True, "valor": 60000,
       "itens": 1, "dataResultado": "2026-03-12"}]
a = ga.regra_fracionamento(
    [compra(id="pf1", valorHomologado=60000, fornecedores=pf),
     compra(id="pf2", valorHomologado=60000, fornecedores=pf)], 2026)
confere("fracionamento: pessoa física nunca agrupada", len(a) == 0)
a = ga.regra_fracionamento(
    [compra(id="r1", valorHomologado=60000, objeto="combustível diesel",
            fornecedores=[forn(60000)]),
     compra(id="r2", valorHomologado=60000, objeto="material de expediente",
            fornecedores=[forn(60000)])], 2026)
confere("fracionamento: ramos diferentes não somam", len(a) == 0)

# ── sancionada ──
def sancoes(**kw):
    s = {"cnpj": "11111111000111", "nome": "EMPRESA EXEMPLO LTDA", "cadastro": "CEIS",
         "categoria": "Impedimento/proibição de contratar com prazo determinado",
         "inicio": "2026-01-01", "fim": "2026-12-31",
         "abrangencia": "Na esfera do órgão sancionador",
         "orgaoSancionador": "PREFEITURA EXEMPLO", "ufSancionador": "RR",
         "esferaSancionador": "MUNICIPAL", "processo": "123/2026"}
    s.update(kw)
    return {"status": "coletado", "sancoes": [s]}


compra_sanc = compra(valorHomologado=80000, fornecedores=[forn(80000)])
a, motivo = ga.regra_sancionada([compra_sanc], sancoes(), 2026)
confere("sancionada mesma esfera/UF: forte, alcance declarado",
        len(a) == 1 and a[0]["forca"] == "forte" and "mesma esfera" in a[0]["alcance"])
a, _ = ga.regra_sancionada([compra_sanc], sancoes(fim="2026-03-11"), 2026)
confere("sancionada: resultado depois do fim da sanção não alerta", len(a) == 0)
a, _ = ga.regra_sancionada(
    [compra(valorHomologado=80000, fornecedores=[forn(80000, data="2025-12-31")])],
    sancoes(), 2026)
confere("sancionada: resultado antes do início não alerta", len(a) == 0)
a, _ = ga.regra_sancionada(
    [compra_sanc], sancoes(esferaSancionador="ESTADUAL", ufSancionador="SP",
                           orgaoSancionador="GOVERNO EXEMPLO SP"), 2026)
confere("sancionada outro ente acima do corte: médio",
        len(a) == 1 and a[0]["forca"] == "médio")
a, _ = ga.regra_sancionada(
    [compra(valorHomologado=10000, fornecedores=[forn(10000)])],
    sancoes(esferaSancionador="ESTADUAL", ufSancionador="SP"), 2026)
confere("sancionada outro ente abaixo do corte declarado não publica", len(a) == 0)
a, _ = ga.regra_sancionada(
    [compra_sanc], sancoes(abrangencia="Todas as esferas",
                           esferaSancionador="ESTADUAL", ufSancionador="SP"), 2026)
confere("sancionada todas as esferas: forte", len(a) == 1 and a[0]["forca"] == "forte")
a, _ = ga.regra_sancionada(
    [compra_sanc], sancoes(abrangencia="No órgão sancionador",
                           orgaoSancionador="OUTRA PREFEITURA"), 2026)
confere("sancionada só no órgão sancionador (outro): médio",
        len(a) == 1 and a[0]["forca"] == "médio")
a, _ = ga.regra_sancionada(
    [compra_sanc], sancoes(abrangencia="Em todos os Poderes da Esfera do órgão sancionador",
                           orgaoSancionador="TRIBUNAL EXEMPLO"), 2026)
confere("sancionada todos os Poderes da esfera: forte mesmo de outro Poder",
        len(a) == 1 and a[0]["forca"] == "forte")
a, _ = ga.regra_sancionada(
    [compra_sanc], sancoes(abrangencia="Sem Informação"), 2026)
confere("sancionada sem abrangência informada: médio declarado",
        len(a) == 1 and a[0]["forca"] == "médio" and "não foi informada" in a[0]["alcance"])
a, _ = ga.regra_sancionada(
    [compra_sanc], sancoes(abrangencia="Sem Informação",
                           categoria="Declaração de Inidoneidade sem prazo determinado"), 2026)
confere("inidoneidade sem abrangência: forte", len(a) == 1 and a[0]["forca"] == "forte")
a, motivo = ga.regra_sancionada([compra_sanc], None, 2026)
confere("sem base de sanções: não verificado com motivo",
        len(a) == 0 and motivo and "não verificada" in motivo)
a, motivo = ga.regra_sancionada(
    [compra_sanc], {"status": "não verificado", "motivo": "download falhou", "sancoes": []}, 2026)
confere("base de sanções não verificada propaga o motivo",
        len(a) == 0 and "download falhou" in motivo)

# ── inexigibilidade em série ──
def inexigs(n_orgaos, valor, **fkw):
    return [compra(id=f"i{i}", modalidade="Inexigibilidade", modalidadeId=9,
                   amparoCodigo=6, orgao=f"ORGAO {i}", cnpjOrgao=f"{i:014d}",
                   valorHomologado=valor, fornecedores=[forn(valor, **fkw)])
            for i in range(n_orgaos)]


a = ga.regra_inexigibilidade_serie(inexigs(5, 20000), 2026)
confere("inexig série: 5 órgãos somando 100 mil alerta",
        len(a) == 1 and a[0]["orgaosDistintos"] == 5)
a = ga.regra_inexigibilidade_serie(inexigs(4, 100000), 2026)
confere("inexig série: 4 órgãos não alerta", len(a) == 0)
a = ga.regra_inexigibilidade_serie(inexigs(5, 19999.99), 2026)
confere("inexig série: soma abaixo de 100 mil não alerta", len(a) == 0)
a = ga.regra_inexigibilidade_serie(inexigs(10, 20000), 2026)
confere("inexig série: 10 órgãos é forte", len(a) == 1 and a[0]["forca"] == "forte")
a = ga.regra_inexigibilidade_serie(
    inexigs(6, 50000, natureza="Autarquia Federal"), 2026)
confere("inexig série: fornecedor público fora", len(a) == 0)

a = ga.regra_inexigibilidade_serie(
    [compra(id=f"e{i}", modalidade="Inexigibilidade", modalidadeId=9, amparoCodigo=6,
            orgao=f"ORGAO {i}", cnpjOrgao=f"{i:014d}", valorHomologado=500000,
            objeto="fornecimento de energia elétrica", fornecedores=[forn(500000)])
     for i in range(6)], 2026)
confere("inexig série: concessionária de energia fora", len(a) == 0)

# ── conjunto: corte e contagem ──
muitas = [compra(id=f"m{i}", valorHomologado=TETO * 2 + i) for i in range(100)]
alertas, contagem, nv = ga.gerar_alertas(muitas, None, 2026)
confere("corte de 80 por regra com contagem detectada",
        contagem["dispensa_acima_teto"] == 100
        and sum(1 for x in alertas if x["regra"] == "dispensa_acima_teto") == 80)
confere("gerar_alertas declara sanções não verificadas", len(nv) == 1)

print(f"\n{len(FALHAS)} falha(s)" if FALHAS else "\ntodos os testes passaram")
sys.exit(1 if FALHAS else 0)
