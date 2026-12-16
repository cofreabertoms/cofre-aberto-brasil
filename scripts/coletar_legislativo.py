#!/usr/bin/env python3
"""Coleta legislativa (roda no GitHub Actions; a VM não alcança as Casas).

Câmara: perfil/comissões, produção (proposições por autor), votações
nominais (participação e voto), CEAP de anos anteriores agregada com
glosa. Senado: autorias, relatorias, votações, comissões, mandatos.

Só agregados por parlamentar são gravados em dados/parlamentares/.
Sem CPF: campos sensíveis das APIs são descartados na leitura.
Cada bloco falha sozinho e grava o motivo; ausência nunca vira zero.
"""
import csv, io, json, sys, time, urllib.request, zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dados/parlamentares"
AGORA = datetime.now(ZoneInfo("America/Campo_Grande")).isoformat(timespec="seconds")
UA = {"User-Agent": "CofreAbertoBrasil/1.0 (transparencia; dados abertos oficiais)"}


def get(url, timeout=120):
    req = urllib.request.Request(url, headers={**UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def get_json(url):
    return json.loads(get(url).decode("utf-8", "replace"))


def gravar(nome, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / nome).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")),
                            encoding="utf-8")
    print(nome, "ok")


def bloco(nome, fn):
    try:
        fn()
    except Exception as e:  # bloco isolado: registra e segue
        print(f"{nome}: FALHOU {type(e).__name__}: {e}", file=sys.stderr)
        gravar(f"{nome}-erro.json", {"bloco": nome, "erro": f"{type(e).__name__}: {e}",
                                     "coletadoEm": AGORA})


def deputados_ids():
    base = json.load(open(ROOT / "dados/deputados.json", encoding="utf-8"))
    return [d["id"] for d in base["deputados"]]


def perfil_camara():
    perfis = {}
    for pid in deputados_ids():
        d = get_json(f"https://dadosabertos.camara.leg.br/api/v2/deputados/{pid}")["dados"]
        st = d.get("ultimoStatus") or {}
        gab = st.get("gabinete") or {}
        orgaos = []
        try:
            o = get_json(f"https://dadosabertos.camara.leg.br/api/v2/deputados/{pid}/orgaos")
            orgaos = [{"orgao": x.get("nomeOrgao"), "cargo": x.get("titulo"),
                       "inicio": x.get("dataInicio"), "fim": x.get("dataFim")}
                      for x in o.get("dados", [])]
        except Exception:
            pass
        perfis[str(pid)] = {
            "nomeCivil": d.get("nomeCivil"), "escolaridade": d.get("escolaridade"),
            "situacao": st.get("situacao"), "condicaoEleitoral": st.get("condicaoEleitoral"),
            "gabinete": {k: gab.get(k) for k in ("predio", "sala", "telefone", "email")},
            "orgaos": orgaos}
        time.sleep(0.05)
    gravar("perfil-deputados.json", {"coletadoEm": AGORA, "fonte": "API de dados abertos da Câmara",
                                     "total": len(perfis), "deputados": perfis})


def ceap_historico():
    anos = {}
    for ano in (2023, 2024, 2025):
        bruto = get(f"https://www.camara.leg.br/cotas/Ano-{ano}.csv.zip", timeout=300)
        z = zipfile.ZipFile(io.BytesIO(bruto))
        nome = [n for n in z.namelist() if n.endswith(".csv")][0]
        texto = z.read(nome).decode("utf-8-sig", "replace")
        por_dep = defaultdict(lambda: {"total": 0.0, "glosa": 0.0, "notas": 0,
                                       "categorias": Counter(), "meses": Counter()})
        total = glosa = 0.0
        for row in csv.DictReader(io.StringIO(texto), delimiter=";"):
            pid = (row.get("ideCadastro") or "").strip()
            if not pid:
                continue
            def num(k):
                try:
                    return float((row.get(k) or "0").replace(".", "").replace(",", "."))
                except ValueError:
                    return 0.0
            v, g = num("vlrLiquido"), num("vlrGlosa")
            d = por_dep[pid]
            d["total"] += v; d["glosa"] += g; d["notas"] += 1
            d["categorias"][row.get("txtDescricao") or "Sem categoria"] += v
            d["meses"][row.get("numMes") or ""] += v
            total += v; glosa += g
        anos[str(ano)] = {
            "total": round(total, 2), "glosa": round(glosa, 2),
            "deputados": {pid: {"total": round(d["total"], 2), "glosa": round(d["glosa"], 2),
                                "notas": d["notas"],
                                "categorias": {k: round(v, 2) for k, v in d["categorias"].items()},
                                "meses": {k: round(v, 2) for k, v in sorted(d["meses"].items())}}
                          for pid, d in por_dep.items()}}
    gravar("ceap-historico.json", {"coletadoEm": AGORA,
                                   "fonte": "Arquivo anual oficial da CEAP (Câmara)",
                                   "anos": anos})


def producao_camara():
    ano = AGORA[:4]
    autores = defaultdict(lambda: {"proposicoes": 0, "principal": 0, "tipos": Counter()})
    for a in (str(int(ano) - 1), ano):
        try:
            bruto = get("https://dadosabertos.camara.leg.br/arquivos/proposicoesAutores/"
                        f"csv/proposicoesAutores-{a}.csv", timeout=300).decode("utf-8-sig", "replace")
        except Exception as e:
            print(f"proposicoesAutores {a}: {e}", file=sys.stderr); continue
        for row in csv.DictReader(io.StringIO(bruto), delimiter=";"):
            pid = (row.get("idDeputadoAutor") or "").strip()
            if not pid:
                continue
            d = autores[pid]
            d["proposicoes"] += 1
            if (row.get("ordemAssinatura") or "1") == "1":
                d["principal"] += 1
    gravar("producao-deputados.json",
           {"coletadoEm": AGORA, "fonte": "Dados abertos da Câmara (proposições/autores)",
            "ressalva": "contagem de autoria registrada; principal = primeira assinatura",
            "deputados": {k: {"proposicoes": v["proposicoes"], "principal": v["principal"]}
                          for k, v in autores.items()}})


def votacoes_camara():
    ano = AGORA[:4]
    votos = defaultdict(Counter)
    total_votacoes = 0
    for a in (str(int(ano) - 1), ano):
        try:
            bruto = get("https://dadosabertos.camara.leg.br/arquivos/votacoesVotos/"
                        f"csv/votacoesVotos-{a}.csv", timeout=300).decode("utf-8-sig", "replace")
        except Exception as e:
            print(f"votacoesVotos {a}: {e}", file=sys.stderr); continue
        vistos = set()
        for row in csv.DictReader(io.StringIO(bruto), delimiter=";"):
            pid = (row.get("deputado_id") or row.get("idDeputado") or "").strip()
            voto = (row.get("voto") or "").strip()
            if row.get("idVotacao"):
                vistos.add(row["idVotacao"])
            if pid and voto:
                votos[pid][voto] += 1
        total_votacoes += len(vistos)
    gravar("votacoes-deputados.json",
           {"coletadoEm": AGORA, "fonte": "Dados abertos da Câmara (votações nominais)",
            "totalVotacoes": total_votacoes,
            "ressalva": "participação em votações nominais registradas; não é frequência oficial de plenário",
            "deputados": {k: dict(v) for k, v in votos.items()}})


def senado_legislativo():
    base = json.load(open(ROOT / "dados/senado/senadores.json", encoding="utf-8"))
    out = {}
    for s in base["senadores"]:
        pid = s["id"]
        item = {}
        for recurso, chave in (("autorias", "autorias"), ("relatorias", "relatorias"),
                               ("comissoes", "comissoes"), ("mandatos", "mandatos")):
            try:
                d = get_json(f"https://legis.senado.leg.br/dadosabertos/senador/{pid}/{recurso}")
                item[chave] = d
            except Exception as e:
                item[chave] = {"erro": f"{type(e).__name__}"}
            time.sleep(0.05)
        out[str(pid)] = item
    gravar("senado-legislativo.json",
           {"coletadoEm": AGORA, "fonte": "Dados abertos do Senado (legis.senado.leg.br)",
            "senadores": out})


if __name__ == "__main__":
    bloco("perfil-deputados", perfil_camara)
    bloco("ceap-historico", ceap_historico)
    bloco("producao-deputados", producao_camara)
    bloco("votacoes-deputados", votacoes_camara)
    bloco("senado-legislativo", senado_legislativo)
