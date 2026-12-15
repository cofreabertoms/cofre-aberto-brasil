#!/usr/bin/env python3
"""Teste offline do coletor de emendas, com fixture sintética (nenhum dado
real). Roda sem rede: monta um ZIP no formato da CGU em diretório temporário,
executa scripts/coletar_emendas.py --arquivo-local e confere as regras:
etapas separadas, indicado não verificado, bancada/comissão fora dos
autores individuais, favorecido pessoa física sem nome/documento, CNPJ
publicado, centavo exato e divergência de confronto visível.

Uso: python3 testes/test_coletar_emendas.py
"""
import csv
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

CAB_PRINCIPAL = ["Código da Emenda", "Ano da Emenda", "Tipo de Emenda",
                 "Código do Autor da Emenda", "Nome do Autor da Emenda",
                 "Número da emenda", "Possui Apoiador/Solicitante? ",
                 "Localidade de aplicação do recurso", "Código Município IBGE",
                 "Município", "Código UF IBGE", "UF", "Região",
                 "Código Função", "Nome Função", "Código Subfunção",
                 "Nome Subfunção", "Código Programa", "Nome Programa",
                 "Código Ação", "Nome Ação", "Código Plano Orçamentário",
                 "Nome Plano Orçamentário", "Valor Empenhado",
                 "Valor Liquidado", "Valor Pago",
                 "Valor Restos A Pagar Inscritos",
                 "Valor Restos A Pagar Cancelados",
                 "Valor Restos A Pagar Pagos"]
CAB_FAV = ["Código da Emenda", "Código do Autor da Emenda",
           "Nome do Autor da Emenda", "Número da emenda", "Tipo de Emenda",
           "Ano/Mês", "Código do Favorecido", "Favorecido",
           "Natureza Jurídica", "Tipo Favorecido", "UF Favorecido",
           "Município Favorecido", "Valor Recebido"]


def linha_principal(cod, tipo, cod_autor, nome, uf, municipio, emp, liq, pago):
    r = {c: "" for c in CAB_PRINCIPAL}
    r.update({"Código da Emenda": cod, "Ano da Emenda": "2026",
              "Tipo de Emenda": tipo, "Código do Autor da Emenda": cod_autor,
              "Nome do Autor da Emenda": nome, "Número da emenda": "0001",
              "Localidade de aplicação do recurso": f"{municipio} - {uf}",
              "Município": municipio, "UF": uf, "Nome Função": "Saúde",
              "Nome Subfunção": "Atenção básica", "Valor Empenhado": emp,
              "Valor Liquidado": liq, "Valor Pago": pago,
              "Valor Restos A Pagar Inscritos": "0,00",
              "Valor Restos A Pagar Cancelados": "0,00",
              "Valor Restos A Pagar Pagos": "0,00"})
    return r


def csv_bytes(cab, linhas):
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=cab, delimiter=";")
    w.writeheader()
    w.writerows(linhas)
    return buf.getvalue().encode("latin-1")


def main():
    principal = [
        linha_principal("202611110001", "Emenda Individual - Transferências "
                        "com Finalidade Definida", "1111", "AUTORA EXEMPLO",
                        "SÃO PAULO", "CAMPINAS", "1.000,10", "900,00", "800,05"),
        linha_principal("202611110002", "Emenda Individual - Transferências "
                        "Especiais", "1111", "AUTORA EXEMPLO",
                        "SÃO PAULO", "CAMPINAS", "500,00", "500,00", "500,00"),
        linha_principal("202671060001", "Emenda de Bancada", "7106",
                        "BANCADA DA BAHIA", "BAHIA", "SALVADOR",
                        "2.000,00", "2.000,00", "1.500,00"),
        linha_principal("202650410001", "Emenda de Comissão", "5041",
                        "COM. DA SAUDE", "DISTRITO FEDERAL", "BRASÍLIA",
                        "300,00", "300,00", "300,00"),
        # ano anterior: fora do corte
        {**linha_principal("202511110001", "Emenda Individual - "
                           "Transferências Especiais", "1111",
                           "AUTORA EXEMPLO", "SÃO PAULO", "CAMPINAS",
                           "9,00", "9,00", "9,00"), "Ano da Emenda": "2025"},
    ]
    favorecidos = [
        {"Código da Emenda": "202611110001", "Código do Autor da Emenda": "1111",
         "Nome do Autor da Emenda": "AUTORA EXEMPLO", "Número da emenda": "0001",
         "Tipo de Emenda": "Emenda Individual - Transferências com Finalidade Definida",
         "Ano/Mês": "202603", "Código do Favorecido": "12345678000190",
         "Favorecido": "FUNDO MUNICIPAL EXEMPLO", "Natureza Jurídica": "Autarquia",
         "Tipo Favorecido": "Pessoa Jurídica", "UF Favorecido": "SP",
         "Município Favorecido": "CAMPINAS", "Valor Recebido": "800,05"},
        {"Código da Emenda": "202611110001", "Código do Autor da Emenda": "1111",
         "Nome do Autor da Emenda": "AUTORA EXEMPLO", "Número da emenda": "0001",
         "Tipo de Emenda": "Emenda Individual - Transferências com Finalidade Definida",
         "Ano/Mês": "202604", "Código do Favorecido": "123456",
         "Favorecido": "PESSOA FISICA EXEMPLO", "Natureza Jurídica": "Sem informação",
         "Tipo Favorecido": "Pessoa Fisica", "UF Favorecido": "SP",
         "Município Favorecido": "CAMPINAS", "Valor Recebido": "- 0,05"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        zpath = tmp / "fixture.zip"
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("EmendasParlamentares.csv",
                       csv_bytes(CAB_PRINCIPAL, principal))
            z.writestr("EmendasParlamentares_PorFavorecido.csv",
                       csv_bytes(CAB_FAV, favorecidos))
        confronto = tmp / "confronto.json"
        confronto.write_text(json.dumps({"parlamentares": [
            {"nome": "Autora Exemplo", "totalEmpenhado": 1500.10,
             "totalPago": 1300.06}]}), encoding="utf-8")  # pago 1 centavo a mais
        saida = tmp / "emendas"
        r = subprocess.run(
            [sys.executable, str(RAIZ / "scripts/coletar_emendas.py"),
             "--ano", "2026", "--arquivo-local", str(zpath),
             "--confronto-json", str(confronto), "--saida-dir", str(saida)],
            capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr

        resumo = json.load(open(saida / "resumo.json", encoding="utf-8"))
        assert resumo["estado"] == "nacional_coletada"
        assert resumo["contagens"] == {
            "emendasDoAno": 4, "autoresIndividuais": 1, "autoresColetivos": 2,
            "pagamentosFavorecidosNoAno": 2, "favorecidosDistintos": 2}, resumo["contagens"]
        g = resumo["etapas"]["geral"]
        assert g["indicado"] is None and resumo["etapas"]["indicadoStatus"] == "nao_verificado"
        assert (g["empenhado"], g["liquidado"], g["pago"]) == (3800.10, 3700.00, 3100.05), g
        assert resumo["etapas"]["autoresIndividuais"]["pago"] == 1300.05
        assert resumo["etapas"]["autoresColetivos"]["pago"] == 1800.00
        assert [x["nome"] for x in resumo["maioresAutoresIndividuaisPorPago"]] == ["Autora Exemplo"]
        assert {x["nome"] for x in resumo["autoresColetivos"]} == {"Bancada da Bahia", "Com. da Saude"}

        autores = list((saida / "2026/autores").glob("*.json"))
        coletivos = list((saida / "2026/coletivos").glob("*.json"))
        assert len(autores) == 1 and len(coletivos) == 2
        autora = json.load(open(autores[0], encoding="utf-8"))
        assert autora["coletivo"] is False and autora["totalEmendas"] == 2
        assert autora["emendas"][0]["uf"] == "SP"
        assert autora["emendas"][0]["indicado"] is None
        assert autora["favorecidosPagamentosNoAno"]["totalRecebidoNoAno"] == 800.00

        fav = json.load(open(saida / "2026/favorecidos.json", encoding="utf-8"))
        texto = json.dumps(fav, ensure_ascii=False)
        assert "PESSOA FISICA EXEMPLO" not in texto and "123456\"" not in texto
        pj = next(x for x in fav["favorecidos"] if x["cnpj"])
        assert pj["cnpj"] == "12.345.678/0001-90" and pj["valorRecebidoNoAno"] == 800.05
        pf = next(x for x in fav["favorecidos"] if x["nome"] is None)
        assert pf["valorRecebidoNoAno"] == -0.05 and "Pessoas físicas" in pf["rotulo"]

        conf = json.load(open(saida / "2026/conferencia.json", encoding="utf-8"))
        assert all(v == "0.00" or float(v) == 0 for v in conf["diferencas"].values()), conf["diferencas"]
        assert conf["totalDeclaradoStatus"] == "nao_verificado"
        div = conf["confrontoComColetaAnterior"]["divergencias"]
        assert len(div) == 1 and div[0]["etapa"] == "pago" and div[0]["diferenca"] == "-0.01", div
        assert len(conf["divergencias"]) == 1  # divergência visível, não absorvida
    print("OK: teste offline de emendas passou (fixture sintética, sem rede).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
