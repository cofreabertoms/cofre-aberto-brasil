#!/usr/bin/env python3
"""Verificação do site gerado: contagens, CPF, nome proibido, HTML e links.

Falha (exit 1) se qualquer checagem não fechar. Roda sobre site/ inteiro.
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
SITE, DADOS = ROOT / "site", ROOT / "dados"
CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}|\d{3}\.\d{3}\.\d{3}\s*-\s*\*{2}")
# Nome do responsável pelo projeto: nunca pode aparecer em arquivo do repo.
# Montado por concatenação para o próprio verificador não conter o nome.
NOME_PROIBIDO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)


class Coletor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ("href", "src") and v:
                self.links.append(v)


def main():
    erros = []
    dep = json.load(open(DADOS / "deputados.json", encoding="utf-8"))["deputados"]
    sen = json.load(open(DADOS / "senado/senadores.json", encoding="utf-8"))["senadores"]
    esperado = {"index.html": 1, "busca/index.html": 1, "ranking/index.html": 1,
                "deputados/index.html": 1, "senadores/index.html": 1,
                "emendas/index.html": 1, "presidencia/index.html": 1,
                "stf/index.html": 1,
                "icp/index.html": 1, "dados/index.html": 1,
                "municipios/index.html": 1, "alertas/index.html": 1}
    for rel in esperado:
        if not (SITE / rel).exists():
            erros.append(f"faltando: site/{rel}")
    # ICP por base: dados/icp.json precisa existir, parsear, não ter nota
    # geral (plano: só nota por base) e bater com a página gerada.
    icp_path = DADOS / "icp.json"
    if not icp_path.exists():
        erros.append("faltando: dados/icp.json (rode scripts/gerar_icp.py)")
    else:
        try:
            icp = json.load(open(icp_path, encoding="utf-8"))
            if icp.get("notaGeral") is not None:
                erros.append("dados/icp.json com nota geral (o plano manda só nota por base)")
            if not icp.get("bases"):
                erros.append("dados/icp.json sem bases")
            for base in icp.get("bases") or []:
                if base.get("status") == "nao_verificado" and base.get("nota") is not None:
                    erros.append(f"base {base.get('id')} não verificado com nota inventada")
        except Exception as e:
            erros.append(f"dados/icp.json não parseia ({e})")
    ufs = sorted(p.name for p in (SITE / "uf").iterdir() if p.is_dir()) if (SITE / "uf").exists() else []
    if len(ufs) != 27:
        erros.append(f"UFs: {len(ufs)} (esperado 27)")
    # V1.1: uma página por município da lista oficial + busca leve.
    municipios = []
    lista_dir = DADOS / "municipios/lista"
    if lista_dir.exists():
        for f in sorted(lista_dir.glob("??.json")):
            municipios.extend(json.load(open(f, encoding="utf-8"))["municipios"])
    paginas_mun = [p for p in (SITE / "municipio").iterdir() if p.is_dir()] \
        if (SITE / "municipio").exists() else []
    if municipios and len(paginas_mun) != len(municipios):
        erros.append(f"páginas de municípios: {len(paginas_mun)} "
                     f"(lista oficial: {len(municipios)})")
    busca_mun = SITE / "municipios-busca.json"
    if municipios:
        if not busca_mun.exists():
            erros.append("faltando: site/municipios-busca.json")
        else:
            texto = busca_mun.read_text(encoding="utf-8")
            if CPF.search(texto) or NOME_PROIBIDO.search(texto):
                erros.append("CPF/nome proibido em site/municipios-busca.json")
            try:
                itens = json.loads(texto)
                if len(itens) != len(municipios):
                    erros.append(f"busca de municípios: {len(itens)} itens "
                                 f"(lista: {len(municipios)})")
            except Exception as e:
                erros.append(f"municipios-busca.json não parseia ({e})")
    fichas_dep = [p for p in (SITE / "deputados").iterdir() if p.is_dir()]
    fichas_sen = [p for p in (SITE / "senadores").iterdir() if p.is_dir()]
    if len(fichas_dep) != len(dep):
        erros.append(f"fichas de deputados: {len(fichas_dep)} (base: {len(dep)})")
    if len(fichas_sen) != len(sen):
        erros.append(f"fichas de senadores: {len(fichas_sen)} (base: {len(sen)})")

    htmls = sorted(SITE.rglob("*.html"))
    links_internos = quebrados = 0
    for arq in htmls:
        texto = arq.read_text(encoding="utf-8")
        if CPF.search(texto):
            erros.append(f"CPF encontrado em {arq.relative_to(SITE)}")
        if NOME_PROIBIDO.search(texto):
            erros.append(f"nome proibido em {arq.relative_to(SITE)}")
        parser = Coletor()
        try:
            parser.feed(texto)
        except Exception as e:  # HTML que não parseia
            erros.append(f"HTML não parseia: {arq.relative_to(SITE)} ({e})")
            continue
        for link in parser.links:
            u = urlparse(link)
            if u.scheme or link.startswith(("#", "mailto:", "data:")):
                continue
            links_internos += 1
            destino = (arq.parent / unquote(u.path)).resolve()
            if destino.is_dir():
                destino = destino / "index.html"
            if not destino.exists():
                quebrados += 1
                if quebrados <= 10:
                    erros.append(f"link quebrado em {arq.relative_to(SITE)}: {link}")
    for extra in ("busca-indice.js", "sitemap.xml"):
        arq = SITE / extra
        if not arq.exists():
            erros.append(f"faltando: site/{extra}")
        else:
            texto = arq.read_text(encoding="utf-8")
            if CPF.search(texto) or NOME_PROIBIDO.search(texto):
                erros.append(f"CPF/nome proibido em site/{extra}")
    csvs = sorted((SITE / "dados").glob("*.csv")) if (SITE / "dados").exists() else []
    if not csvs:
        erros.append("nenhum CSV em site/dados/ (rode scripts/gerar_csvs.py)")
    for arq in csvs:
        texto = arq.read_text(encoding="utf-8")
        if CPF.search(texto) or NOME_PROIBIDO.search(texto):
            erros.append(f"CPF/nome proibido em dados/{arq.name}")
    urls = (SITE / "sitemap.xml").read_text(encoding="utf-8").count("<url>") \
        if (SITE / "sitemap.xml").exists() else 0
    esperado_urls = 12 + 27 + len(dep) + len(sen) + len(municipios)
    if urls != esperado_urls:
        erros.append(f"sitemap: {urls} URLs (esperado {esperado_urls})")
    total_bytes = sum(p.stat().st_size for p in SITE.rglob("*") if p.is_file())

    print(f"páginas HTML: {len(htmls)} | UFs: {len(ufs)} | fichas: "
          f"{len(fichas_dep)} deputados + {len(fichas_sen)} senadores | "
          f"municípios: {len(paginas_mun)} | "
          f"links internos conferidos: {links_internos} ({quebrados} quebrados) | "
          f"sitemap: {urls} URLs | site: {total_bytes / 1e6:.1f} MB")
    if erros:
        print("FALHOU:")
        for e in erros:
            print(" -", e)
        return 1
    print("OK: contagens fecham, CPF = 0, nome proibido = 0, HTML parseia, links internos íntegros.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
