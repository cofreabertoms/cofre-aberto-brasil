#!/usr/bin/env python3
"""Coletor nacional da CEAP (Cota para o Exercício da Atividade Parlamentar)
da Câmara dos Deputados — Cofre Aberto Brasil.

Fonte primária: arquivo anual oficial publicado pela Câmara
(https://www.camara.leg.br/cotas/Ano-AAAA.csv.zip), sem filtro de UF.
Lista de deputados em exercício: API de Dados Abertos da Câmara
(https://dadosabertos.camara.leg.br/api/v2/deputados), paginada pelos
links "next", sem filtro de UF.

Saídas (relativas à raiz do repositório):
  dados/deputados.json
  dados/ceap/<ano>/<UF>.json          um arquivo por UF
  dados/ceap/<ano>/conferencia.json   conferência registro a registro

Regras:
  - CPF nunca é gravado: o campo txtCNPJCPF só entra quando é CNPJ de
    empresa (14 dígitos, sem começar com 000 — 000... é CPF completado
    com zeros), reformatado pelos dígitos (a máscara do CSV vem
    deslocada). CPF mascarado embutido no nome do fornecedor é removido.
    A coluna "cpf" do CSV (do deputado) nunca é lida para a saída.
  - Valores somados em Decimal (centavo exato); divergência entre soma
    das notas, soma das categorias e total gravado é registrada na
    conferência, nunca absorvida.
  - Datas/horários em America/Campo_Grande.
  - Se o download falhar, o script sai com erro e não toca nos dados
    já gravados.

Uso: python3 scripts/coletar_ceap.py [--ano 2026]
     [--arquivo-local /tmp/Ano-2026.csv.zip]   (só para teste offline)
     [--deputados-local /tmp/deputados.json]  (só para teste offline)
"""
import argparse
import csv
import io
import json
import re
import sys
import time
import zipfile
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "dados"
TZ = ZoneInfo("America/Campo_Grande")
HEADERS = {
    "User-Agent": "CofreAbertoBrasil/1.0 (transparencia publica)",
    "Accept": "*/*",
}
URL_CEAP = "https://www.camara.leg.br/cotas/Ano-{ano}.csv.zip"
URL_DEPUTADOS = (
    "https://dadosabertos.camara.leg.br/api/v2/deputados"
    "?ordem=ASC&ordenarPor=nome&itens=100"
)

# CPF mascarado embutido no nome do fornecedor (ex.: "FULANO ***.123.456-**")
# e CPF completo formatado, por segurança.
_CPF_MASCARADO = re.compile(r"\s*(?:\*\*\*\.[\d*]{3}\.[\d*]{3}-\*\*|\d{3}\.\d{3}\.\d{3}-\d{2})")


def agora_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def log(msg):
    print(f"[{datetime.now(TZ).strftime('%H:%M:%S')}] {msg}", flush=True)


_NOME_RESERVADO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)


def limpar_fornecedor(nome):
    """Remove CPF embutido e omite nome de fornecedor homônimo do nome
    reservado do projeto (valor e CNPJ ficam)."""
    nome = _CPF_MASCARADO.sub("", nome or "").strip(" -")
    if _NOME_RESERVADO.search(nome):
        return "Fornecedor (nome omitido)"
    return nome


def cnpj_publico(txt):
    """CNPJ de empresa formatado pelos dígitos, ou None.

    11 dígitos = CPF (nunca grava). 14 dígitos começando com 000 = CPF
    completado com zeros à esquerda (nunca grava). A máscara do CSV da
    Câmara vem deslocada (ex.: "049.904.400/0019-4"), por isso reformata.
    """
    n = "".join(ch for ch in str(txt or "") if ch.isdigit())
    if len(n) == 14 and not n.startswith("000"):
        return f"{n[:2]}.{n[2:5]}.{n[5:8]}/{n[8:12]}-{n[12:]}"
    return None


def parse_valor(txt):
    """vlrLiquido do CSV: vírgula decimal (ponto de milhar quando houver)."""
    s = str(txt or "").strip()
    if not s:
        return Decimal("0")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return Decimal("0")


def baixar_ceap(ano, destino):
    """Baixa o arquivo anual oficial em streaming para /tmp, com retries."""
    url = URL_CEAP.format(ano=ano)
    ultimo_erro = None
    for tentativa in range(1, 4):
        try:
            log(f"Baixando CEAP nacional {ano}: {url} (tentativa {tentativa}/3)")
            with requests.get(url, headers=HEADERS, timeout=300, stream=True) as r:
                r.raise_for_status()
                with open(destino, "wb") as f:
                    for bloco in r.iter_content(1 << 20):
                        f.write(bloco)
            log(f"Download ok: {destino} ({destino.stat().st_size} bytes)")
            return url
        except Exception as e:  # erro exato reportado ao final
            ultimo_erro = e
            log(f"  tentativa {tentativa} falhou: {type(e).__name__}: {e}")
            if tentativa < 3:
                time.sleep(5 * tentativa)
    raise RuntimeError(f"download da CEAP {ano} falhou: {type(ultimo_erro).__name__}: {ultimo_erro}")


def processar_ceap(caminho_zip, ano):
    """Lê o CSV anual sem filtro de UF. Devolve (por_deputado, campos_csv)."""
    por_dep = {}
    with zipfile.ZipFile(caminho_zip) as z:
        nome_csv = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        with z.open(nome_csv) as f:
            leitor = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"), delimiter=";")
            campos = leitor.fieldnames or []
            for row in leitor:
                try:
                    dep_id = int(row.get("ideCadastro") or 0)
                except ValueError:
                    continue
                if not dep_id:
                    continue
                valor = parse_valor(row.get("vlrLiquido"))
                cat = (row.get("txtDescricao") or "").strip() or "Outros"
                try:
                    mes = int(row.get("numMes") or 0) or None
                except ValueError:
                    mes = None
                data = (row.get("datEmissao") or "")[:10] or (
                    f"{ano}-{mes:02d}-01" if mes else None
                )
                nota = {
                    "data": data,
                    "categoria": cat,
                    "fornecedor": limpar_fornecedor(row.get("txtFornecedor")),
                    "valor": float(valor),
                    "doc": _NOME_RESERVADO.sub("(nome omitido)", (row.get("txtNumero") or "").strip()),
                    "urlNotaFiscal": (row.get("urlDocumento") or "").strip() or None,
                    "mes": mes,
                    "codDocumento": (row.get("ideDocumento") or "").strip() or None,
                }
                cnpj = cnpj_publico(row.get("txtCNPJCPF"))
                if cnpj:
                    nota["cnpj"] = cnpj
                d = por_dep.setdefault(dep_id, {
                    "nome": "", "partido": "", "uf": "",
                    "total": Decimal("0"), "cats": {}, "notas": [],
                    "_ultima_data": "", "_ufs": Counter(),
                })
                d["total"] += valor
                d["cats"][cat] = d["cats"].get(cat, Decimal("0")) + valor
                d["notas"].append(nota)
                uf = (row.get("sgUF") or "").strip().upper()
                if uf:
                    d["_ufs"][uf] += 1
                # nome/partido/UF da nota mais recente (partido pode mudar no ano)
                if (data or "") >= d["_ultima_data"]:
                    d["_ultima_data"] = data or ""
                    d["nome"] = (row.get("txNomeParlamentar") or "").strip() or d["nome"]
                    d["partido"] = (row.get("sgPartido") or "").strip() or d["partido"]
                    if uf:
                        d["uf"] = uf
    for d in por_dep.values():
        if not d["uf"] and d["_ufs"]:
            d["uf"] = d["_ufs"].most_common(1)[0][0]
        d["notas"].sort(key=lambda n: n["data"] or "", reverse=True)
        del d["_ultima_data"], d["_ufs"]
    return por_dep, campos


def buscar_deputados():
    """Lista nacional de deputados em exercício, paginando pelos links next."""
    deputados, url, pagina = [], URL_DEPUTADOS, 0
    while url:
        pagina += 1
        ultimo_erro = None
        for tentativa in range(1, 4):
            try:
                r = requests.get(url, headers={**HEADERS, "Accept": "application/json"}, timeout=60)
                r.raise_for_status()
                payload = r.json()
                break
            except Exception as e:
                ultimo_erro = e
                log(f"  deputados pág. {pagina} tentativa {tentativa} falhou: {type(e).__name__}: {e}")
                if tentativa < 3:
                    time.sleep(5 * tentativa)
        else:
            raise RuntimeError(
                f"lista de deputados falhou na página {pagina}: "
                f"{type(ultimo_erro).__name__}: {ultimo_erro}"
            )
        for item in payload.get("dados", []):
            deputados.append({
                "id": item.get("id"),
                "nome": item.get("nome"),
                "partido": item.get("siglaPartido"),
                "uf": item.get("siglaUf"),
                "foto": item.get("urlFoto"),
                "legislatura": item.get("idLegislatura"),
            })
        url = next((l.get("href") for l in payload.get("links", []) if l.get("rel") == "next"), None)
    deputados.sort(key=lambda d: (d["nome"] or ""))
    log(f"Deputados em exercício: {len(deputados)} ({pagina} páginas)")
    return deputados


def gravar_json_compacto(path, cabecalho, chave_mapa, mapa):
    """JSON compacto, uma linha por deputado (diffs pequenos)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    linhas = [
        f"{json.dumps(k)}:{json.dumps(v, ensure_ascii=False, separators=(',', ':'))}"
        for k, v in mapa.items()
    ]
    texto = (
        json.dumps(cabecalho, ensure_ascii=False)[:-1]
        + f',"{chave_mapa}":{{\n' + ",\n".join(linhas) + "\n}}\n"
    )
    path.write_text(texto, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ano", type=int, default=datetime.now(TZ).year)
    ap.add_argument("--arquivo-local", help="zip da CEAP já baixado (teste offline)")
    ap.add_argument("--deputados-local", help="JSON com a lista de deputados (teste offline)")
    args = ap.parse_args()
    ano = args.ano
    atualizado = agora_iso()

    # 1) CEAP nacional (arquivo anual oficial, sem filtro de UF)
    if args.arquivo_local:
        caminho_zip = Path(args.arquivo_local)
        fonte_ceap = URL_CEAP.format(ano=ano)
        log(f"Usando arquivo local (teste): {caminho_zip}")
    else:
        caminho_zip = Path("/tmp") / f"Ano-{ano}.csv.zip"
        fonte_ceap = baixar_ceap(ano, caminho_zip)
    por_dep, campos_csv = processar_ceap(caminho_zip, ano)
    total_notas = sum(len(d["notas"]) for d in por_dep.values())
    total_valor = sum((d["total"] for d in por_dep.values()), Decimal("0"))
    log(f"CEAP {ano}: {total_notas} notas, {len(por_dep)} deputados com nota, "
        f"R$ {total_valor:.2f}")

    # 2) Deputados em exercício (API, paginação por links next, sem siglaUf)
    if args.deputados_local:
        deputados = json.loads(Path(args.deputados_local).read_text(encoding="utf-8"))["deputados"]
        log(f"Deputados (arquivo local de teste): {len(deputados)}")
    else:
        deputados = buscar_deputados()
    DADOS.mkdir(parents=True, exist_ok=True)
    (DADOS / "deputados.json").write_text(json.dumps({
        "ultimaAtualizacao": atualizado,
        "fonte": URL_DEPUTADOS,
        "total": len(deputados),
        "deputados": deputados,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log(f"dados/deputados.json: {len(deputados)} deputados")

    # 3) Um arquivo por UF
    por_uf = {}
    for dep_id, d in por_dep.items():
        por_uf.setdefault(d["uf"] or "SEM_UF", {})[dep_id] = d
    pasta_ano = DADOS / "ceap" / str(ano)
    for uf, deps in sorted(por_uf.items()):
        mapa = {}
        for dep_id in sorted(deps):
            d = deps[dep_id]
            mapa[str(dep_id)] = {
                "nome": d["nome"],
                "partido": d["partido"],
                "uf": d["uf"],
                "total": float(d["total"]),
                "totalNotas": len(d["notas"]),
                "categorias": [
                    {"categoria": k, "valor": float(v)}
                    for k, v in sorted(d["cats"].items(), key=lambda x: -x[1])
                ],
                "notas": d["notas"],
            }
        cab = {
            "ultimaAtualizacao": atualizado,
            "ano": ano,
            "uf": uf,
            "fonte": fonte_ceap,
            "totalNotas": sum(len(d["notas"]) for d in deps.values()),
            "totalValor": float(sum((d["total"] for d in deps.values()), Decimal("0"))),
        }
        gravar_json_compacto(pasta_ano / f"{uf}.json", cab, "deputados", mapa)
    log(f"dados/ceap/{ano}/: {len(por_uf)} UFs gravadas")

    # 4) Conferência: notas x categorias x total, e cruzamento com a lista
    campo_total_declarado = next(
        (c for c in campos_csv if "total" in c.lower() and "deputad" in c.lower()), None
    )
    conf_deps, divergencias = {}, []
    for dep_id in sorted(por_dep):
        d = por_dep[dep_id]
        soma_notas = sum((Decimal(str(n["valor"])) for n in d["notas"]), Decimal("0"))
        soma_cats = sum(d["cats"].values(), Decimal("0"))
        registro = {
            "nome": d["nome"], "uf": d["uf"],
            "somaNotas": float(soma_notas),
            "somaCategorias": float(soma_cats),
            "totalGravado": float(d["total"]),
            "divergenciaNotasCategorias": float(soma_notas - soma_cats),
            "divergenciaNotasTotal": float(soma_notas - d["total"]),
        }
        conf_deps[str(dep_id)] = registro
        if registro["divergenciaNotasCategorias"] or registro["divergenciaNotasTotal"]:
            divergencias.append({"id": dep_id, **registro})
    ids_exercicio = {d["id"] for d in deputados}
    ids_ceap = set(por_dep)
    fora_da_lista = [
        {"id": i, "nome": por_dep[i]["nome"], "uf": por_dep[i]["uf"],
         "partido": por_dep[i]["partido"], "total": float(por_dep[i]["total"]),
         "totalNotas": len(por_dep[i]["notas"])}
        for i in sorted(ids_ceap - ids_exercicio)
    ]
    sem_nota = [
        {"id": d["id"], "nome": d["nome"], "uf": d["uf"], "partido": d["partido"]}
        for d in deputados if d["id"] not in ids_ceap
    ]
    conferencia = {
        "ultimaAtualizacao": atualizado,
        "ano": ano,
        "fonte": fonte_ceap,
        "campoTotalDeclaradoNoCsv": campo_total_declarado,
        "observacaoTotalDeclarado": (
            None if campo_total_declarado else
            "o CSV anual não traz total declarado por deputado; "
            "conferência é soma das notas x soma das categorias x total gravado"
        ),
        "totaisNacionais": {
            "notas": total_notas,
            "valor": float(total_valor),
            "deputadosComNota": len(por_dep),
            "deputadosEmExercicio": len(deputados),
            "ufs": len(por_uf),
        },
        "divergencias": divergencias,
        "ceapForaDaListaEmExercicio": fora_da_lista,
        "emExercicioSemNotaNaCeap": sem_nota,
        "deputados": conf_deps,
    }
    pasta_ano.mkdir(parents=True, exist_ok=True)
    (pasta_ano / "conferencia.json").write_text(
        json.dumps(conferencia, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    log(f"Conferência: {len(divergencias)} divergência(s); "
        f"{len(fora_da_lista)} id(s) na CEAP fora da lista em exercício; "
        f"{len(sem_nota)} em exercício sem nota na CEAP")
    log("Coleta CEAP nacional concluída.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"ERRO: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
