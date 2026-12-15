#!/usr/bin/env python3
"""Ponte provisória da base de deputados, enquanto a coleta nacional não roda.

Em 15/12/2026 o proxy de saída da máquina de desenvolvimento recusou
*.camara.leg.br (403), então scripts/coletar_ceap.py não conseguiu baixar o
arquivo anual nacional nem a lista da API. Este script semeia, a partir da
base já coletada do Cofre Aberto MS, o que já existe de verdade:

- dados/deputados.json: 513 deputados (505 da lista nacional do MS + 8 de MS
  com foto e cota), declarando a origem e a data da coleta original;
- dados/ceap/2026/MS.json: notas da CEAP dos 8 deputados de MS, no mesmo
  formato que coletar_ceap.py grava;
- dados/ceap/2026/conferencia.json: conferência do que foi semeado e o
  registro do bloqueio da coleta nacional.

Quando coletar_ceap.py rodar (GitHub Actions ou egress liberado), ele
sobrescreve os três arquivos com a coleta nacional completa.
"""
import json, re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
MS = Path.home() / "workspace/cofre-aberto-ms-aral"
AGORA = datetime.now(ZoneInfo("America/Campo_Grande")).isoformat(timespec="seconds")
CPF_MASC = re.compile(r"\s*\*\*\*\.[\d.]+-\*\*|\s*\d{3}\.\d{3}\.\d{3}-\d{2}")


def limpar_fornecedor(nome):
    return CPF_MASC.sub("", nome or "").strip()


def cnpj_publico(txt):
    n = "".join(ch for ch in str(txt or "") if ch.isdigit())
    if len(n) == 14 and not n.startswith("000"):
        return f"{n[:2]}.{n[2:5]}.{n[5:8]}/{n[8:12]}-{n[12:]}"
    return None


def main():
    outros = json.load(open(MS / "config/deputados_federais_outros_estados.json", encoding="utf-8"))["paginas"]
    ms = json.load(open(MS / "dados/deputados_federais_ms.json", encoding="utf-8"))
    ceap_ms = json.load(open(MS / "dados/ceap_federal/MS.json", encoding="utf-8"))

    deputados = []
    for d in outros:
        deputados.append({"id": d["id"], "nome": d["nome"], "partido": d.get("partido"),
                          "uf": d["uf"], "foto": None, "legislatura": None})
    for d in ms["deputados"]:
        deputados.append({"id": d["id"], "nome": d["nome"], "partido": d.get("partido"),
                          "uf": "MS", "foto": d.get("foto"), "legislatura": None})
    deputados.sort(key=lambda d: d["nome"])
    (ROOT / "dados").mkdir(parents=True, exist_ok=True)
    (ROOT / "dados/deputados.json").write_text(json.dumps({
        "ultimaAtualizacao": ms["ultimaAtualizacao"],
        "fonte": "API de dados abertos da Câmara dos Deputados, via base do Cofre Aberto MS",
        "origem": "semeado da base do Cofre Aberto MS em " + AGORA +
                  "; coleta nacional direta pendente (proxy da máquina recusou camara.leg.br em 15/12/2026)",
        "total": len(deputados), "deputados": deputados,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    pasta = ROOT / "dados/ceap/2026"
    pasta.mkdir(parents=True, exist_ok=True)
    por_id, conferencia = {}, []
    total_notas, total_valor = 0, 0.0
    for d in ms["deputados"]:
        notas = []
        for n in ceap_ms["parlamentares"].get(str(d["id"]), []):
            nota = {"data": n.get("data"), "categoria": (n.get("categoria") or "").strip(),
                    "fornecedor": limpar_fornecedor(n.get("fornecedor")),
                    "valor": n.get("valor"), "doc": n.get("doc"),
                    "urlNotaFiscal": n.get("urlNotaFiscal"), "mes": n.get("mes"),
                    "codDocumento": n.get("codDocumento")}
            cnpj = cnpj_publico(n.get("cnpjCpfFornecedor") or n.get("cnpjCpf"))
            if cnpj:
                nota["cnpj"] = cnpj
            notas.append({k: v for k, v in nota.items() if v not in (None, "")})
        notas.sort(key=lambda n: n.get("data") or "", reverse=True)
        soma = round(sum(n.get("valor") or 0 for n in notas), 2)
        cats = {}
        for n in notas:
            cats[n["categoria"]] = round(cats.get(n["categoria"], 0) + (n.get("valor") or 0), 2)
        por_id[str(d["id"])] = {
            "nome": d["nome"], "partido": d.get("partido"), "uf": "MS",
            "total": soma, "totalNotas": len(notas),
            "totalDeclaradoFonte": d.get("cotaGastaAno"),
            "categorias": [{"categoria": k, "valor": v}
                           for k, v in sorted(cats.items(), key=lambda x: -x[1])],
            "notas": notas}
        total_notas += len(notas)
        total_valor = round(total_valor + soma, 2)
        declarada = d.get("cotaGastaAno")
        conferencia.append({"id": d["id"], "nome": d["nome"], "uf": "MS",
                            "somaNotas": soma, "totalDeclaradoFonte": declarada,
                            "diferenca": round(soma - declarada, 2) if declarada is not None else None})
    cab = {"ultimaAtualizacao": ceap_ms["ultimaAtualizacao"], "ano": 2026, "uf": "MS",
           "fonte": "CEAP — arquivo anual oficial da Câmara dos Deputados, via base do Cofre Aberto MS",
           "origem": "semeado da base do Cofre Aberto MS em " + AGORA,
           "totalNotas": total_notas, "totalValor": total_valor}
    linhas = [f"{json.dumps(k)}:{json.dumps(v, ensure_ascii=False, separators=(',', ':'))}"
              for k, v in sorted(por_id.items(), key=lambda x: int(x[0]))]
    (pasta / "MS.json").write_text(
        json.dumps(cab, ensure_ascii=False)[:-1] + ',"deputados":{\n' + ",\n".join(linhas) + "\n}}\n",
        encoding="utf-8")

    (pasta / "conferencia.json").write_text(json.dumps({
        "geradoEm": AGORA, "ano": 2026,
        "coletaNacional": "não verificado — em 15/12/2026 o proxy de saída da máquina de "
                          "desenvolvimento recusou *.camara.leg.br (403 Forbidden); o coletor "
                          "scripts/coletar_ceap.py está pronto para rodar no GitHub Actions",
        "semeado": {"uf": "MS", "deputados": len(por_id), "notas": total_notas,
                    "totalValor": total_valor,
                    "coletaOriginal": ceap_ms["ultimaAtualizacao"]},
        "divergencias": [c for c in conferencia if c["diferenca"] not in (0, 0.0, None)],
        "conferenciaPorDeputado": conferencia,
        "deputadosSemCeapColetada": len(deputados) - len(por_id),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"deputados: {len(deputados)} | CEAP MS: {len(por_id)} deputados, "
          f"{total_notas} notas, R$ {total_valor:,.2f} | divergências: "
          f"{sum(1 for c in conferencia if c['diferenca'] not in (0, 0.0, None))}")


if __name__ == "__main__":
    main()
