#!/usr/bin/env python3
"""Cofre Aberto Brasil — coleta do Senado Federal (lista nacional + CEAPS).

Adaptado do coletor do Cofre Aberto MS (scripts/coletar_dados.py, funções
buscar_recursos_senador, carregar_notas_ceaps_senado e coletar_senado_brasil),
sem filtro de UF. Fontes oficiais:
- Lista em exercício: legis.senado.leg.br/dadosabertos/senador/lista/atual
- Recursos por senador (CEAPS, extras, pessoal, benefícios):
  adm.senado.gov.br/ergon-ng-reports/api/v1/senadores/<id>/recursos-utilizados
- Notas individuais da CEAPS do ano:
  adm.senado.gov.br/adm-dadosabertos/api/v1/senadores/despesas_ceaps/<ano>

Grava, no mesmo formato da base migrada:
- dados/senado/senadores.json      (lista nacional)
- dados/senado/notas/<UF>.json     (notas CEAPS por UF, {id: [notas]})

Regras:
- CPF nunca é publicado: o campo cnpjCpf é removido quando é CPF (11 dígitos,
  formatado ou não) ou CPF mascarado; CPF mascarado no nome do fornecedor (ou
  em outro texto da nota) é retirado do texto. CNPJ de empresa fica.
- Se a lista ou as notas não vierem (fonte fora do ar / vazia), nada é
  sobrescrito: a coleta aborta e os arquivos anteriores ficam como estão.
- Datas em America/Campo_Grande. O ano de referência vira em 1º de fevereiro
  (em janeiro ainda chegam as notas de dezembro do ano anterior).
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
SAIDA_PADRAO = ROOT / "dados" / "senado"
FUSO = ZoneInfo("America/Campo_Grande")

HEADERS = {
    "User-Agent": "CofreAbertoBrasil/1.0 (transparencia publica)",
    "Accept": "application/json",
}

# CPF mascarado como a fonte publica: grupos de 3 dígitos/asteriscos separados
# por ponto, hífen e 2 dígitos/asteriscos (ex.: asteriscos no 1º grupo, ou nos
# grupos do meio).
CPF_MASCARADO = re.compile(r"(?:\d{3}|\*{3})\.(?:\d{3}|\*{3})\.(?:\d{3}|\*{3})-(?:\d{2}|\*{2})")
CPF_FORMATADO = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")


def agora_cg():
    """Data e hora em Campo Grande, no formato que a base sempre gravou."""
    return datetime.now(timezone.utc).astimezone(FUSO).replace(tzinfo=None)


def ano_referencia(hoje=None):
    hoje = hoje or agora_cg().date()
    return hoje.year if hoje.month >= 2 else hoje.year - 1


def log(msg):
    print(msg, flush=True)


def limpar_texto(txt):
    """Retira CPF mascarado/formatado de um texto (ex.: nome do fornecedor)."""
    if not isinstance(txt, str):
        return txt
    if not (CPF_MASCARADO.search(txt) or CPF_FORMATADO.search(txt)):
        return txt  # sem CPF, o texto fica exatamente como a fonte publicou
    txt = CPF_MASCARADO.sub("", txt)
    txt = CPF_FORMATADO.sub("", txt)
    return re.sub(r"\s{2,}", " ", txt).strip(" -")


def eh_cpf(valor):
    """True se cnpjCpf é CPF: mascarado ou 11 dígitos. CNPJ (14) fica."""
    v = (valor or "").strip()
    if not v:
        return False
    if "*" in v:
        return True
    return len(re.sub(r"\D", "", v)) == 11


def limpar_nota(nota):
    """Cópia da nota sem CPF: remove cnpjCpf de pessoa física e limpa textos."""
    n = dict(nota)
    if eh_cpf(n.get("cnpjCpf")):
        n.pop("cnpjCpf", None)
    for campo in ("fornecedor", "detalhamento"):
        if isinstance(n.get(campo), str):
            n[campo] = limpar_texto(n[campo])
    return {k: v for k, v in n.items() if v not in (None, "") and k != "mes"}


def buscar_recursos_senador(sen_id, ano):
    """CEAPS, gastos extras, benefícios e pessoal de um senador na API oficial.
    A API redireciona (302) de ergon-ng-reports para adm-dadosabertos e agrupa
    tudo dentro de data[0]."""
    r = requests.get(
        f"https://adm.senado.gov.br/ergon-ng-reports/api/v1/senadores/{sen_id}/recursos-utilizados"
        f"?ano={ano}&formato=json",
        headers=HEADERS, timeout=20,
    )
    r.raise_for_status()
    registros = r.json().get("data") or []
    if not registros:
        return None
    reg = registros[0]

    ceaps = {item["recurso"]: float(item.get("valor") or 0)
             for item in reg.get("cotas", {}).get("despesas", [])}
    extras = {item["recurso"]: float(item.get("valor") or 0)
              for item in reg.get("gastosNaoInclusos", {}).get("despesas", [])}

    pessoal = {}
    for grupo in reg.get("pessoal", []):
        comissionados = sum(v["quantidade"] for v in grupo.get("vinculos", [])
                            if v.get("vinculo") == "Comissionado")
        if grupo.get("local") == "Gabinete":
            pessoal["gabinete"] = grupo.get("quantidadeTotalEscritorio")
            pessoal["gabineteComissionados"] = comissionados
        elif "Apoio" in (grupo.get("local") or ""):
            pessoal["escritorio"] = grupo.get("quantidadeTotalEscritorio")
            pessoal["escritorioComissionados"] = comissionados

    beneficios = {}
    for b in reg.get("beneficios", []):
        if b.get("beneficio") == "Auxílio-Moradia":
            beneficios["auxilioMoradia"] = b.get("utilizacao")
        elif b.get("beneficio") == "Imóvel Funcional":
            beneficios["imovelFuncional"] = b.get("utilizacao")

    return {
        "ceaps": ceaps,
        "gastosExtras": extras,
        "pessoal": pessoal,
        "beneficios": beneficios,
        "totalCeaps": reg.get("cotas", {}).get("totalValor"),
        "totalExtras": reg.get("gastosNaoInclusos", {}).get("totalValor"),
        "ano": reg.get("ano", ano),
    }


def carregar_notas_ceaps(ano):
    """Notas fiscais individuais da CEAPS de todos os senadores no ano.
    Devolve {codSenador: [notas]} ou None se a fonte não responder."""
    url = f"https://adm.senado.gov.br/adm-dadosabertos/api/v1/senadores/despesas_ceaps/{ano}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=180)
        r.raise_for_status()
        itens = r.json()
        if not isinstance(itens, list) or not itens:
            raise ValueError("formato inesperado ou lista vazia")
    except Exception as e:
        log(f"  ⚠️ Notas CEAPS indisponíveis: {e} — mantendo notas anteriores")
        return None
    por_sen = {}
    for n in itens:
        por_sen.setdefault(n.get("codSenador"), []).append(limpar_nota({
            "data": n.get("data"),
            "categoria": re.split(r",\s*(?:compreendendo|inclusive)\b",
                                  n.get("tipoDespesa") or "")[0].strip().rstrip("."),
            "fornecedor": (n.get("fornecedor") or "").strip(),
            "cnpjCpf": (n.get("cpfCnpj") or "").strip(),
            "doc": (n.get("documento") or "").strip(),
            "tipoDocumento": n.get("tipoDocumento"),
            "detalhamento": n.get("detalhamento"),
            "valor": round(float(n.get("valorReembolsado") or 0), 2),
        }))
    for notas in por_sen.values():
        notas.sort(key=lambda x: x.get("data") or "", reverse=True)
    log(f"  Notas CEAPS {ano}: {len(itens)} notas de {len(por_sen)} senadores")
    return por_sen


def exercicio_senador(p, hoje_iso=None):
    """(em exercício?, texto) pelo exercício mais recente do mandato."""
    hoje_iso = hoje_iso or agora_cg().date().isoformat()
    m = p.get("Mandato") or {}
    ex = (m.get("Exercicios") or {}).get("Exercicio") or []
    ex = ex if isinstance(ex, list) else [ex]
    if not ex:
        return True, None
    ult = max(ex, key=lambda e: e.get("DataInicio") or "")
    fim = ult.get("DataFim")
    if fim and fim[:10] <= hoje_iso:
        causa = (ult.get("DescricaoCausaAfastamento") or "").strip()
        papel = (m.get("DescricaoParticipacao") or "").strip()
        dia = f"{fim[8:10]}/{fim[5:7]}/{fim[:4]}"
        if papel.lower() == "titular":
            return False, f"titular licenciado desde {dia}" + (f" ({causa.lower()})" if causa else "")
        return False, f"{papel.lower() or 'suplente'} — exercício encerrado em {dia}" + (
            f" ({causa.lower()})" if causa else "")
    return True, None


def coletar(ano, saida):
    hoje = agora_cg().strftime("%Y-%m-%dT%H:%M:%S")
    log(f"Coletando Senado nacional (ano de referência {ano})...")

    # Dados anteriores: foto e cota já publicadas não somem se a fonte falhar
    # para um senador; e nada é gravado se a lista/notas não vierem.
    sens_ant = {}
    try:
        ant = json.load(open(saida / "senadores.json", encoding="utf-8"))
        sens_ant = {s["id"]: s for s in ant.get("senadores", [])}
    except Exception:
        pass

    try:
        r = requests.get(
            "https://legis.senado.leg.br/dadosabertos/senador/lista/atual",
            headers=HEADERS, timeout=60,
        )
        r.raise_for_status()
        parlamentares = (r.json().get("ListaParlamentarEmExercicio", {})
                         .get("Parlamentares", {}).get("Parlamentar", []))
        if not parlamentares:
            raise ValueError("lista vazia")
    except Exception as e:
        log(f"  ⚠️ API Senado indisponível: {e} — mantendo dados anteriores, nada gravado")
        return 1

    notas = carregar_notas_ceaps(ano)
    if notas is None:
        log("  ⚠️ Sem notas CEAPS — mantendo dados anteriores, nada gravado")
        return 1

    senadores = []
    for p in parlamentares:  # lista nacional, sem filtro de UF
        ident = p.get("IdentificacaoParlamentar", {})
        sid = int(ident.get("CodigoParlamentar", 0))
        uf = ident.get("UfParlamentar") or (p.get("Mandato") or {}).get("UfParlamentar")
        ant_s = sens_ant.get(sid, {})
        em_exercicio, situacao = exercicio_senador(p)

        registro = {
            "id": sid,
            "nome": ident.get("NomeParlamentarFormatado") or ident.get("NomeParlamentar"),
            "partido": ident.get("SiglaPartidoParlamentar"),
            "uf": uf,
            "foto": ant_s.get("foto") or ident.get("UrlFotoParlamentar") or
                    f"https://legis.senado.leg.br/senadores/fotos-oficiais/{sid}",
            "urlTransparencia": f"https://www6g.senado.leg.br/transparencia/sen/{sid}/?ano={ano}",
            "emExercicio": em_exercicio,
            "situacaoExercicio": situacao,
        }
        if ant_s.get("urlPerfil"):
            registro["urlPerfil"] = ant_s["urlPerfil"]

        # Recursos do ano corrente; se vier zerado, cai para o ano anterior
        # (senador sem cota publicada no ano fica com cotaGastaAno null).
        time.sleep(0.5)
        recursos = None
        for tentativa_ano in (ano, ano - 1):
            try:
                recursos = buscar_recursos_senador(sid, tentativa_ano)
                if recursos and (recursos["totalCeaps"] or recursos["totalExtras"]):
                    break
            except Exception as e:
                log(f"    API Senado erro para {registro['nome']} ({tentativa_ano}): {e}")
        if recursos:
            registro.update({
                "cotaGastaAno": round(recursos["totalCeaps"], 2) if recursos["totalCeaps"]
                                else (ant_s.get("cotaGastaAno")
                                      if ant_s.get("anoReferencia") == recursos["ano"] else None),
                "ceaps": recursos["ceaps"],
                "gastosExtras": recursos["gastosExtras"],
                "pessoal": recursos["pessoal"],
                "beneficios": recursos["beneficios"],
                "anoReferencia": recursos["ano"],
                "fonteCeaps": f"adm.senado.gov.br — dados de {hoje}",
            })
        else:  # fonte falhou para este senador: mantém o já publicado
            for campo in ("cotaGastaAno", "ceaps", "gastosExtras", "pessoal",
                          "beneficios", "anoReferencia", "fonteCeaps"):
                if campo in ant_s:
                    registro[campo] = ant_s[campo]
        senadores.append(registro)
        log(f"  ✓ {registro['nome']} ({uf}) — cota {registro.get('cotaGastaAno')}")

    n_ex = sum(1 for s in senadores if s.get("emExercicio", True))
    data = {
        "ultimaAtualizacao": hoje,
        "ano": ano,
        "fonte": f"API do Senado Federal — {hoje}",
        "totalSenadores": n_ex,
        "totalNaLista": len(senadores),
        "senadores": senadores,
    }

    # Notas por UF: um arquivo por estado, parlamentar sem nota entra com []
    por_uf = {}
    for s in senadores:
        if s.get("uf"):
            por_uf.setdefault(s["uf"], {})[str(s["id"])] = notas.get(s["id"], [])

    (saida / "notas").mkdir(parents=True, exist_ok=True)
    (saida / "senadores.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for uf, mapa in sorted(por_uf.items()):
        cab = {"ultimaAtualizacao": hoje, "ano": ano, "uf": uf,
               "fonte": "CEAPS — API de dados abertos do Senado (adm.senado.gov.br)",
               "totalNotas": sum(len(v) for v in mapa.values())}
        linhas = [f"{json.dumps(pid)}:{json.dumps(ns, ensure_ascii=False, separators=(',', ':'))}"
                  for pid, ns in sorted(mapa.items(), key=lambda x: int(x[0]))]
        texto = (json.dumps(cab, ensure_ascii=False)[:-1]
                 + ',"parlamentares":{\n' + ",\n".join(linhas) + "\n}}\n")
        (saida / "notas" / f"{uf}.json").write_text(texto, encoding="utf-8")
    log(f"✅ {len(senadores)} senadores ({n_ex} em exercício), "
        f"{sum(len(v) for m in por_uf.values() for v in m.values())} notas em {len(por_uf)} UFs")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Coleta Senado nacional (lista + CEAPS) "
                                             "para dados/senado/.")
    ap.add_argument("--ano", type=int, default=None,
                    help="ano de referência (padrão: regra de 1º de fevereiro, "
                         "America/Campo_Grande)")
    ap.add_argument("--saida", type=Path, default=SAIDA_PADRAO,
                    help=f"pasta de saída (padrão: {SAIDA_PADRAO})")
    args = ap.parse_args(argv)
    return coletar(args.ano or ano_referencia(), args.saida)


if __name__ == "__main__":
    sys.exit(main())
