#!/usr/bin/env python3
"""Experiência do parlamentar do Cofre Aberto Brasil (standalone).

Roda DEPOIS de gerar_fichas.py (e de gerar_site.py) e sobrescreve/expande:
  deputados/<slug>/ e senadores/<slug>/      ficha completa
  deputados/<slug>/notas/ (+ notas.csv)      todas as notas, com filtro
  deputados/ e senadores/                    álbum com foto e filtros
  ranking/                                   as duas Casas, com filtros
  comparar/ voos/ equipes/ panorama/         páginas novas
  bussola-gastos/ bussola/                   dispersão do mix / votações
  parlamentares.json                         índice p/ comparar e busca

Não edita layout.py nem os outros geradores: usa layout.pagina/CSS e
acrescenta CSS próprio da experiência. Texto 100% próprio.

Dados locais: dados/deputados.json, dados/ceap/2026/<UF>.json,
dados/senado/senadores.json + dados/senado/notas/<UF>.json,
dados/emendas/2026/autores/*.json e, SE existirem,
dados/parlamentares/*.json (patrimônio/equipe/presença/produção),
referencias.json (subsídio) e emendas-autor.json. Ausência nunca vira
zero: vira "não verificado" com o motivo. Divergência soma x declarado
fica visível, sem ajuste. Sem CPF (documento só sai se for CNPJ de 14
dígitos), sem nome de servidor (equipe só agregada), ranking sempre com
a média da Casa ao lado. Linguagem: "sinal de atenção".
"""
import csv
import html
import io
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DADOS, SITE = ROOT / "dados", ROOT / "site"
AGORA = datetime.now(ZoneInfo("America/Campo_Grande"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
from layout import contador, pagina  # noqa: E402

MESES = ["jan", "fev", "mar", "abr", "mai", "jun",
         "jul", "ago", "set", "out", "nov", "dez"]

# Mesmo cuidado de gerar_fichas.py: fornecedor homônimo do nome reservado
# do projeto sai com o nome omitido (valor e CNPJ ficam).
_NOME_RESERVADO = re.compile(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", re.IGNORECASE)
_CPF_FORMATADO = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")


# ------------------------------------------------------------------ utils
def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def brl(v):
    if v is None:
        return "não verificado"
    sinal = "-" if v < 0 else ""
    return sinal + "R$ " + f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pct(parte, total):
    if parte is None or not total:
        return "não verificado"
    return f"{parte / total * 100:.1f}%".replace(".", ",")


def vezes(v, media):
    if v is None or not media:
        return "não verificado"
    return f"{v / media:.2f}x".replace(".", ",")


def inteiro(v):
    return f"{v:,}".replace(",", ".")


def data_br(iso):
    if not iso:
        return "sem data na fonte"
    p = str(iso)[:10].split("-")
    return f"{p[2]}/{p[1]}/{p[0]}" if len(p) == 3 else str(iso)


def slug(nome, uf, usados, pid):
    """Réplica exata da função de gerar_fichas.py (mesmos slugs)."""
    base = unicodedata.normalize("NFD", nome).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-") + "-" + uf.lower()
    if base in usados:
        base = f"{base}-{pid}"
    usados.add(base)
    return base


def norm(nome):
    s = unicodedata.normalize("NFD", nome or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


def fornecedor_publico(nome):
    nome = _CPF_FORMATADO.sub("(documento omitido)", (nome or "").strip())
    if _NOME_RESERVADO.search(nome):
        return "Fornecedor (nome omitido)"
    return nome or "Fornecedor não informado na fonte"


def documento_publico(doc):
    """Só CNPJ (14 dígitos) é publicado; CPF ou documento curto, nunca."""
    digitos = re.sub(r"\D", "", str(doc or ""))
    if len(digitos) != 14:
        return None
    return (f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/"
            f"{digitos[8:12]}-{digitos[12:]}")


def url_segura(u):
    u = str(u or "").strip()
    return u if u.startswith(("http://", "https://")) else None


def carregar_json(caminho):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ------------------------------------------------------- grupos de gasto
# Agrupamento nosso, declarado na metodologia das páginas, para comparar
# Câmara e Senado apesar dos nomes de categoria diferentes nas fontes.
GRUPOS = ["Divulgação", "Locomoção e transporte", "Passagens",
          "Escritório e material", "Alimentação e hospedagem",
          "Consultorias e apoio", "Telefonia e correios", "Segurança",
          "Auxílio-moradia", "Outros"]


def grupo_categoria(categoria):
    c = norm(categoria).upper()
    if "DIVULGACAO" in c:
        return "Divulgação"
    if "PASSAGEM" in c or "PASSAGENS" in c:
        return "Passagens"
    if any(t in c for t in ("COMBUSTIVEIS", "LOCOMOCAO", "LOCACAO OU FRETAMENTO DE VEICULOS",
                            "TAXI", "PEDAGIO", "ESTACIONAMENTO", "AERONAVES", "EMBARCACOES")):
        return "Locomoção e transporte"
    if any(t in c for t in ("ESCRITORIO", "MATERIAL DE CONSUMO", "ALUGUEL DE IMOVEIS")):
        return "Escritório e material"
    if "ALIMENTACAO" in c or "HOSPEDAGEM" in c:
        return "Alimentação e hospedagem"
    if "CONSULTORIA" in c or "APOIO" in c:
        return "Consultorias e apoio"
    if "TELEFONIA" in c or "POSTAIS" in c or "ASSINATURA" in c:
        return "Telefonia e correios"
    if "SEGURANCA" in c:
        return "Segurança"
    if "AUXILIO MORADIA" in c or "AUXILIO-MORADIA" in c:
        return "Auxílio-moradia"
    return "Outros"


# ------------------------------------------- dados opcionais (se existirem)
def _indexar_extra(registros, indice):
    """Indexa registros de dados/parlamentares por id, slug e nome."""
    if isinstance(registros, dict):
        itens = registros.get("parlamentares") or registros.get("registros")
        if itens is None:
            itens = [{"_chave": k, **v} if isinstance(v, dict) else {"_chave": k, "valor": v}
                     for k, v in registros.items()
                     if k not in ("ultimaAtualizacao", "fonte", "ano", "total")]
    elif isinstance(registros, list):
        itens = registros
    else:
        return
    for r in itens:
        if not isinstance(r, dict):
            continue
        for chave in (r.get("id"), r.get("idParlamentar"), r.get("slug"),
                      r.get("_chave"), norm(r.get("nome") or "")):
            if chave not in (None, ""):
                indice.setdefault(str(chave), r)


def carregar_extras():
    """dados/parlamentares/*.json, referencias.json, emendas-autor.json.

    Tudo opcional: o que não existir volta vazio e a página declara
    "não verificado" com o motivo, sem inventar número.
    """
    extra, referencias, emendas_autor, especificos = {}, None, None, {}
    pasta = DADOS / "parlamentares"
    if pasta.is_dir():
        for f in sorted(pasta.glob("*.json")):
            dados = carregar_json(f)
            especificos[f.stem] = dados
            if f.name == "referencias.json":
                referencias = dados
            elif f.name == "emendas-autor.json":
                emendas_autor = dados
            else:
                _indexar_extra(dados, extra)
    for caminho in (DADOS / "referencias.json", ROOT / "config" / "referencias.json"):
        if referencias is None and caminho.exists():
            referencias = carregar_json(caminho)
    for caminho in (DADOS / "emendas-autor.json", DADOS / "emendas" / "emendas-autor.json"):
        if emendas_autor is None and caminho.exists():
            emendas_autor = carregar_json(caminho)
    return extra, referencias, emendas_autor, especificos


def referencia_por_id(referencias, prefixo, casa):
    """Item de referencias.json (lista) por prefixo de id e Casa."""
    if not isinstance(referencias, dict):
        return None
    for item in referencias.get("referencias") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("id") or "").startswith(prefixo) and \
                item.get("casa") in (casa, "camara_e_senado"):
            return item
    return None


def subsidio_referencia(referencias, casa):
    """Extrai subsídio de referencias.json em formatos tolerantes.

    Devolve (valor, periodo, fonte, ressalva) ou (None, None, motivo, None).
    A ressalva de verificação do arquivo vai para a página: referência não
    reconferida no ato oficial nunca é exibida como conferida.
    """
    if not referencias:
        return None, None, ("arquivo referencias.json ainda não existe na base local; "
                            "sem a referência oficial coletada, o subsídio não é estimado"), None
    item = referencia_por_id(referencias, "subsidio", casa)
    if item and isinstance(item.get("valorMensal"), (int, float)):
        fonte = item.get("fonte") or "referencias.json"
        if item.get("vigencia"):
            fonte += f' · vigência: {item["vigencia"]}'
        return float(item["valorMensal"]), "mês", str(fonte), \
            item.get("statusVerificacao") or item.get("ressalva")
    candidatos = [referencias]
    if isinstance(referencias, dict):
        for chave in (casa, "camara" if casa == "camara" else "senado",
                      "deputados" if casa == "camara" else "senadores", "geral"):
            if isinstance(referencias.get(chave), dict):
                candidatos.insert(0, referencias[chave])
    for base in candidatos:
        if not isinstance(base, dict):
            continue
        sub = base.get("subsidio") if isinstance(base.get("subsidio"), dict) else base
        for campo, periodo in (("subsidioMensal", "mês"), ("valorMensal", "mês"),
                               ("mensal", "mês"), ("subsidioAnual", "ano"),
                               ("valorAnual", "ano"), ("anual", "ano"),
                               ("valor", "mês")):
            v = sub.get(campo)
            if isinstance(v, (int, float)):
                fonte = sub.get("fonte") or base.get("fonte") or "referencias.json"
                return float(v), periodo, str(fonte), sub.get("statusVerificacao")
    return None, None, ("referencias.json existe, mas sem campo de subsídio "
                        "reconhecido para esta Casa; não é estimado"), None


def emendas_do_extra(emendas_autor, p):
    """emendas-autor.json (se existir) tem prioridade sobre a base CGU."""
    if not emendas_autor:
        return None
    indice = {}
    _indexar_extra(emendas_autor, indice)
    r = indice.get(str(p["id"])) or indice.get(p["slug"]) or indice.get(norm(p["nome"]))
    if not isinstance(r, dict):
        return None
    totais = r.get("totais") if isinstance(r.get("totais"), dict) else r
    if not any(isinstance(totais.get(k), (int, float))
               for k in ("empenhado", "liquidado", "pago")):
        return None
    return {"totalEmendas": r.get("totalEmendas"),
            "totais": {k: totais.get(k) for k in
                       ("indicado", "empenhado", "liquidado", "pago")},
            "indicadoMotivo": r.get("indicadoMotivo"),
            "origem": "emendas-autor.json"}


def patrimonio_do_extra(registro):
    if not isinstance(registro, dict):
        return None
    for chave in ("patrimonio", "bensTse", "declaracaoBens", "bens"):
        v = registro.get(chave)
        if isinstance(v, (int, float)):
            return {"total": float(v), "ano": registro.get("anoPatrimonio"),
                    "cargo": registro.get("cargoPatrimonio"),
                    "fonte": registro.get("fontePatrimonio") or "dados/parlamentares"}
        if isinstance(v, dict):
            total = next((v[k] for k in ("totalDeclarado", "total", "valorTotal", "valor")
                          if isinstance(v.get(k), (int, float))), None)
            if total is not None:
                return {"total": float(total), "ano": v.get("anoEleicao") or v.get("ano"),
                        "numeroBens": v.get("numeroBens"),
                        "cargo": v.get("cargo"), "fonte": v.get("fonte") or "TSE"}
    return None


def equipe_do_extra(registro):
    if not isinstance(registro, dict):
        return None
    v = registro.get("equipe") or registro.get("pessoal")
    if not isinstance(v, dict):
        return None
    def num(*chaves):
        return next((v[k] for k in chaves if isinstance(v.get(k), (int, float))), None)
    equipe = {"gabinete": num("gabinete", "gabineteQtd"),
              "escritorio": num("escritorio", "escritorioQtd"),
              "total": num("total", "totalQtd"),
              "custo": num("custo", "custoFolha", "folha", "custoAnual"),
              "custoPeriodo": v.get("custoPeriodo") or "ano",
              "fonte": v.get("fonte") or "dados/parlamentares"}
    if equipe["total"] is None and (equipe["gabinete"] is not None
                                    or equipe["escritorio"] is not None):
        equipe["total"] = (equipe["gabinete"] or 0) + (equipe["escritorio"] or 0)
    return equipe if any(equipe[k] is not None for k in ("gabinete", "escritorio", "total")) else None


# ------------------------------------------------------------------ carga
def carregar_pessoas():
    extra, referencias, emendas_autor, especificos = carregar_extras()

    # Emendas por autor já coletadas (CGU): casamento só por nome exato
    # normalizado; sem correspondência exata, "não verificado" — nunca zero
    # e nunca chute entre homônimos.
    autores_emendas = defaultdict(list)
    autores_por_codigo = {}
    pasta_autores = DADOS / "emendas" / "2026" / "autores"
    if pasta_autores.is_dir():
        for f in sorted(pasta_autores.glob("*.json")):
            e = carregar_json(f)
            if e and not e.get("coletivo"):
                autores_emendas[norm(e.get("nome"))].append(e)
                autores_por_codigo[str(e.get("codigo"))] = e
    # emendas-autor.json: mapa código CGU -> {casa, id, nome} do parlamentar
    codigo_por_parlamentar = {}
    if isinstance(emendas_autor, dict) and isinstance(emendas_autor.get("autores"), dict):
        for codigo, ref in emendas_autor["autores"].items():
            if isinstance(ref, dict) and ref.get("id") is not None:
                codigo_por_parlamentar[(ref.get("casa"), str(ref["id"]))] = str(codigo)

    pessoas, coletas = [], {}

    # --- Câmara
    base_dep = carregar_json(DADOS / "deputados.json") or {"deputados": []}
    coletas["camara"] = base_dep.get("ultimaAtualizacao")
    ceap = {}
    for f in sorted((DADOS / "ceap" / "2026").glob("??.json")):
        d = carregar_json(f) or {}
        coletas["ceap"] = d.get("ultimaAtualizacao") or coletas.get("ceap")
        for pid, dep in (d.get("deputados") or {}).items():
            ceap[str(pid)] = dep
    usados = set()
    for d in base_dep.get("deputados", []):
        dep = ceap.get(str(d["id"]))
        pessoas.append({
            "id": d["id"], "nome": d["nome"], "partido": d.get("partido"),
            "uf": d["uf"], "casa": "camara", "casa_label": "Câmara dos Deputados",
            "cargo": "Deputado federal", "foto": url_segura(d.get("foto")),
            "slug": slug(d["nome"], d["uf"], usados, d["id"]),
            "notas": (dep or {}).get("notas") or [],
            "declarado": (dep or {}).get("totalDeclaradoFonte"),
            "motivo_sem_cota": ("nenhuma nota deste deputado consta no arquivo anual "
                                "oficial da CEAP na coleta mais recente; a fonte não "
                                "informa se é cota não usada, posse recente ou "
                                "defasagem de apresentação"),
            "url_oficial": f"https://www.camara.leg.br/deputados/{d['id']}",
            "senado": None,
        })

    # --- Senado
    base_sen = carregar_json(DADOS / "senado" / "senadores.json") or {"senadores": []}
    coletas["senado"] = base_sen.get("ultimaAtualizacao")
    notas_sen = {}
    for f in sorted((DADOS / "senado" / "notas").glob("??.json")):
        d = carregar_json(f) or {}
        for pid, notas in (d.get("parlamentares") or {}).items():
            notas_sen[str(pid)] = notas
    usados = set()
    for s in base_sen.get("senadores", []):
        pessoas.append({
            "id": s["id"], "nome": s["nome"], "partido": s.get("partido"),
            "uf": s["uf"], "casa": "senado", "casa_label": "Senado Federal",
            "cargo": "Senador", "foto": url_segura(s.get("foto")),
            "slug": slug(s["nome"], s["uf"], usados, s["id"]),
            "notas": notas_sen.get(str(s["id"])) or [],
            "declarado": s.get("cotaGastaAno"),
            "motivo_sem_cota": ("a base coletada do Senado não trouxe notas nem cota "
                                "para este senador em 2026; fica como não verificado "
                                "até a próxima coleta confirmar"),
            "url_oficial": url_segura(s.get("urlTransparencia") or s.get("urlPerfil")),
            "senado": s,
        })

    for p in pessoas:
        p["pasta_url"] = ("deputados" if p["casa"] == "camara" else "senadores")
        p["url"] = f"{p['pasta_url']}/{p['slug']}/"
        notas = sorted(p["notas"], key=lambda n: (n.get("data") or "", n.get("valor") or 0),
                       reverse=True)
        p["notas"] = notas
        p["total"] = round(sum(n.get("valor") or 0 for n in notas), 2) if notas else None
        cats = Counter()
        grupos = Counter()
        mensal = [0.0] * 12
        mensal_n = [0] * 12
        sem_data = 0
        forn = {}
        passagens = [n for n in notas
                     if grupo_categoria(n.get("categoria")) == "Passagens"]
        for n in notas:
            valor = n.get("valor") or 0
            cat = (n.get("categoria") or "Sem categoria na fonte").strip().rstrip(".")
            cats[cat] += valor
            grupos[grupo_categoria(cat)] += valor
            data = str(n.get("data") or "")
            if len(data) >= 7 and data[:4] == "2026" and data[5:7].isdigit() \
                    and 1 <= int(data[5:7]) <= 12:
                mensal[int(data[5:7]) - 1] += valor
                mensal_n[int(data[5:7]) - 1] += 1
            else:
                sem_data += 1
            nome_f = fornecedor_publico(n.get("fornecedor"))
            cnpj = documento_publico(n.get("cnpj") or n.get("cnpjCpf"))
            chave = cnpj or norm(nome_f)
            reg = forn.setdefault(chave, {"nome": nome_f, "cnpj": cnpj,
                                          "valor": 0.0, "notas": 0})
            reg["valor"] += valor
            reg["notas"] += 1
        p["categorias"] = [(k, round(v, 2)) for k, v in cats.most_common()]
        p["grupos"] = {g: round(grupos.get(g, 0.0), 2) for g in GRUPOS
                       if grupos.get(g)}
        p["mensal"] = [round(v, 2) for v in mensal]
        p["mensal_n"] = mensal_n
        p["sem_data"] = sem_data
        p["fornecedores"] = sorted(forn.values(), key=lambda r: -r["valor"])
        for r in p["fornecedores"]:
            r["valor"] = round(r["valor"], 2)
        p["passagens"] = {"notas": len(passagens),
                          "total": round(sum(n.get("valor") or 0 for n in passagens), 2)
                          if passagens else None}
        # registro extra opcional (dados/parlamentares)
        registro = (extra.get(str(p["id"])) or extra.get(p["slug"])
                    or extra.get(norm(p["nome"])))
        p["extra"] = registro if isinstance(registro, dict) else None
        p["patrimonio"] = patrimonio_do_extra(p["extra"])
        p["equipe_extra"] = equipe_do_extra(p["extra"])
        # patrimônio TSE e equipe detalhada (arquivos específicos, se existirem)
        pat_base = especificos.get("patrimonio") or {}
        pat_reg = (pat_base.get("parlamentares") or {}).get(
            f"{'deputado' if p['casa'] == 'camara' else 'senador'}:{p['id']}")
        if isinstance(pat_reg, dict) and pat_reg.get("status") == "declarado" \
                and isinstance(pat_reg.get("totalDeclarado"), (int, float)):
            p["patrimonio"] = {"total": float(pat_reg["totalDeclarado"]),
                               "ano": pat_reg.get("anoEleicao"),
                               "cargo": pat_reg.get("cargo"),
                               "numeroBens": pat_reg.get("numeroBens"),
                               "fonte": "TSE — declaração de bens do candidato"}
        elif isinstance(pat_reg, dict):
            p["patrimonio_motivo"] = (
                f"casamento com a candidatura de {pat_reg.get('anoEleicao')} "
                f"feito, mas sem bens na base do TSE para aquela eleição; "
                f"ausência na base não é patrimônio zero comprovado")
        equipe_base = especificos.get("equipe-senado") or {}
        detalhe = (equipe_base.get("gabinetes") or {}).get(f"senador:{p['id']}")
        p["equipe_detalhe"] = detalhe if isinstance(detalhe, dict) else None
        # emendas: casamento por id via emendas-autor.json; senão nome exato
        p["emendas"] = None
        codigo = codigo_por_parlamentar.get((p["casa"], str(p["id"])))
        if codigo and codigo in autores_por_codigo:
            e = autores_por_codigo[codigo]
            p["emendas"] = {
                "totalEmendas": e.get("totalEmendas"),
                "totais": {k: (e.get("totais") or {}).get(k) for k in
                           ("indicado", "empenhado", "liquidado", "pago")},
                "indicadoMotivo": e.get("indicadoMotivo"),
                "origem": "CGU — emendas de 2026 por autor, casamento por id "
                          "do parlamentar (emendas-autor.json)"}
        if p["emendas"] is None:
            p["emendas"] = emendas_do_extra(emendas_autor, p)
        if p["emendas"] is None:
            achados = autores_emendas.get(norm(p["nome"])) or []
            if len(achados) == 1:
                e = achados[0]
                p["emendas"] = {
                    "totalEmendas": e.get("totalEmendas"),
                    "totais": {k: (e.get("totais") or {}).get(k) for k in
                               ("indicado", "empenhado", "liquidado", "pago")},
                    "indicadoMotivo": e.get("indicadoMotivo"),
                    "origem": "CGU — emendas de 2026 por autor, casamento por nome exato"}
            elif len(achados) > 1:
                p["emendas_motivo"] = ("há mais de um autor de emendas com este nome "
                                       "na base da CGU e o casamento não é seguro; "
                                       "não atribuímos valor sem conferência")
            else:
                p["emendas_motivo"] = ("nenhum autor de emendas de 2026 com este nome "
                                       "exato consta na base coletada da CGU; a fonte "
                                       "não permite afirmar se é ausência de emenda, "
                                       "nome divergente ou defasagem — por isso não "
                                       "verificado, nunca zero")
        p.setdefault("emendas_motivo", None)

    # médias e posições por Casa (soma das notas dos com nota coletada)
    medias = {}
    for casa in ("camara", "senado"):
        com = [p for p in pessoas if p["casa"] == casa and p["total"] is not None]
        medias[casa] = {"media": round(sum(p["total"] for p in com) / len(com), 2)
                        if com else None,
                        "com_cota": len(com),
                        "total_casa": round(sum(p["total"] for p in com), 2),
                        "notas": sum(len(p["notas"]) for p in com)}
        for pos, p in enumerate(sorted(com, key=lambda x: -x["total"]), 1):
            p["posicao"] = pos
        for p in pessoas:
            if p["casa"] == casa:
                p.setdefault("posicao", None)
                p["media_casa"] = medias[casa]["media"]
    return pessoas, medias, coletas, referencias


# ------------------------------------------------------------- apresentação
CSS_EXTRA = """
.subnav{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 4px}
.subnav a{border:1px solid var(--border);border-radius:99px;padding:5px 12px;
font-size:.82rem;text-decoration:none;color:var(--ink-soft);background:var(--surface-2)}
.subnav a:hover,.subnav a.ativo{color:var(--accent);border-color:var(--accent)}
.botoes{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.botoes a,.botoes button{border:1px solid var(--border);border-radius:var(--raio-1);
padding:8px 14px;font-size:.86rem;text-decoration:none;color:var(--ink);
background:var(--surface-2);cursor:pointer;font-family:inherit}
.botoes a:hover,.botoes button:hover{border-color:var(--accent);color:var(--accent)}
.botoes .principal{background:var(--accent);color:#070910;font-weight:700;border-color:var(--accent)}
.filtros{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0;align-items:end}
.filtros label{display:flex;flex-direction:column;gap:4px;font-size:.78rem;
color:var(--ink-caption);text-transform:uppercase;letter-spacing:.04em}
.filtros select,.filtros input{background:var(--surface-2);color:var(--ink);
border:1px solid var(--border);border-radius:var(--raio-1);padding:9px 10px;
font:inherit;font-size:.9rem;min-height:40px}
.album{display:grid;grid-template-columns:repeat(auto-fill,minmax(215px,1fr));gap:14px;margin:18px 0}
.pcard{background:linear-gradient(165deg,var(--surface-2),var(--surface));border:1px solid var(--border);
border-radius:var(--raio-3);padding:0 16px 16px;text-decoration:none;color:var(--ink);display:block;
overflow:hidden;transition:transform .15s,border-color .15s}
.pcard:hover{border-color:var(--accent);transform:translateY(-3px)}
.pcard .topo{position:relative;margin:0 -16px 12px}
.pcard img{width:100%;height:190px;object-fit:cover;object-position:top center;display:block;background:var(--surface-3)}
.pcard .pos{position:absolute;top:10px;right:10px}
.pcard .pos{background:var(--accent-soft);color:var(--accent);font-weight:700;
border-radius:99px;padding:2px 9px;font-size:.78rem}
.pcard .nome{font-family:Sora,Inter,sans-serif;font-weight:700;font-size:1rem;margin:10px 0 2px}
.pcard .valor{font-family:Sora,Inter,sans-serif;font-weight:800;font-size:1.15rem;color:var(--accent);margin-top:8px}
.donut-wrap{display:flex;gap:26px;align-items:center;flex-wrap:wrap;margin:16px 0;
background:var(--surface);border:1px solid var(--border-soft);border-radius:var(--raio-3);padding:22px}
.donut{width:190px;height:190px;border-radius:50%;flex:0 0 auto;position:relative}
.donut::after{content:"";position:absolute;inset:26%;border-radius:50%;background:var(--surface)}
.donut-legenda{flex:1;min-width:260px}
.donut-legenda .linha{align-items:center}
.ponto-cat{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:8px;vertical-align:-1px}
.meses{display:grid;grid-template-columns:repeat(12,1fr);gap:7px;align-items:end;height:180px;margin:14px 0 4px;
background:var(--surface);border:1px solid var(--border-soft);border-radius:var(--raio-3);padding:18px 16px 10px}
.meses .mes{display:flex;flex-direction:column;justify-content:flex-end;height:100%;text-align:center}
.meses .col{background:linear-gradient(180deg,#f5c842,#c98500);border-radius:5px 5px 0 0;min-height:2px}
.meses .rot{font-size:.68rem;color:var(--ink-caption);margin-top:5px;text-transform:uppercase}
.neg{color:var(--red)!important}
.selo-estorno{background:rgba(255,92,92,.14);color:var(--red);border-radius:99px;
padding:1px 8px;font-size:.72rem;font-weight:700}
.selo-casa{border-radius:99px;padding:1px 8px;font-size:.72rem;font-weight:700}
.selo-camara{background:rgba(57,135,229,.16);color:#7db3f2}
.selo-senado{background:rgba(245,200,66,.16);color:var(--accent)}
.comparar-grade{display:grid;grid-template-columns:1fr 1fr;gap:12px}
@media(max-width:700px){.comparar-grade{grid-template-columns:1fr}
.meses{gap:3px}.meses .rot{font-size:.55rem}}
"""

SECOES = [("deputados/", "Deputados"), ("senadores/", "Senadores"),
          ("ranking/", "Ranking"), ("comparar/", "Comparar"),
          ("voos/", "Voos e passagens"), ("equipes/", "Equipes"),
          ("panorama/", "Panorama"), ("bussola-gastos/", "Bússola de gastos"),
          ("bussola/", "Bússola de votações")]


def subnav(prefixo, ativo=None):
    return '<nav class="subnav" aria-label="Parlamentares">' + "".join(
        f'<a href="{prefixo}{destino}"{" class=ativo" if destino == ativo else ""}>'
        f'{esc(rotulo)}</a>' for destino, rotulo in SECOES) + "</nav>"


def montar(titulo, corpo, rodape, prefixo, ativo=None):
    return pagina(titulo, corpo, rodape, prefixo=prefixo, ativo=ativo).replace(
        "</style>", CSS_EXTRA + "</style>", 1)


def rodape_padrao(coletas):
    return (f'Fontes: CEAP — arquivo anual oficial da Câmara dos Deputados '
            f'(coleta de {data_br(coletas.get("ceap"))}); CEAPS — dados abertos do '
            f'Senado Federal (coleta de {data_br(coletas.get("senado"))}); emendas — '
            f'CGU. Página gerada em {AGORA.strftime("%d/%m/%Y")} (America/Campo_Grande). '
            f'Divergência fica visível, sem tolerância; ausência de dado é '
            f'"não verificado" com o motivo, nunca zero.')


def cartao(num, rot):
    return f'<div class="cartao"><div class="num">{num}</div><div class="rot">{rot}</div></div>'


def linha(rotulo, valor):
    return f'<div class="linha"><span>{rotulo}</span><b>{valor}</b></div>'


def aviso_nv(titulo, motivo):
    return (f'<div class="aviso"><b>Não verificado — {esc(titulo)}:</b> '
            f'{esc(motivo)}</div>')


def compartilhar(nome):
    texto = f"{nome} — cota, notas e emendas conferidos no Cofre Aberto Brasil"
    return ('<div class="botoes" data-compartilhar data-texto="' + esc(texto) + '">'
            '<button type="button" data-copiar>Copiar link</button>'
            '<a data-whatsapp target="_blank" rel="noopener" href="#">WhatsApp</a>'
            '<a data-x target="_blank" rel="noopener" href="#">Postar no X</a></div>'
            "<script>(function(){var b=document.querySelector('[data-compartilhar]');"
            "if(!b)return;var url=location.href,t=b.dataset.texto;"
            "b.querySelector('[data-whatsapp]').href='https://wa.me/?text='+encodeURIComponent(t+' '+url);"
            "b.querySelector('[data-x]').href='https://twitter.com/intent/tweet?text='+encodeURIComponent(t)+'&url='+encodeURIComponent(url);"
            "b.querySelector('[data-copiar]').addEventListener('click',function(){var btn=this;"
            "function ok(){btn.textContent='Link copiado';setTimeout(function(){btn.textContent='Copiar link'},2000)}"
            "if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(url).then(ok)}"
            "else{var i=document.createElement('input');i.value=url;document.body.appendChild(i);i.select();"
            "try{document.execCommand('copy');ok()}catch(e){}i.remove()}});})();</script>")


def equipe_de(p):
    """Equipe agregada (sem nome de servidor) ou None com motivo."""
    if p["equipe_extra"]:
        return p["equipe_extra"]
    if p["casa"] == "senado" and p["senado"]:
        pessoal = p["senado"].get("pessoal") or {}
        if pessoal:
            gabinete = pessoal.get("gabinete")
            escritorio = pessoal.get("escritorio")
            return {"gabinete": gabinete, "escritorio": escritorio,
                    "gabineteComissionados": pessoal.get("gabineteComissionados"),
                    "escritorioComissionados": pessoal.get("escritorioComissionados"),
                    "total": (gabinete or 0) + (escritorio or 0),
                    "total_parcial": escritorio is None or gabinete is None,
                    "custo": None, "fonte": "Senado Federal — pessoal do gabinete"}
    return None


def bloco_equipe(p):
    equipe = equipe_de(p)
    if not equipe:
        motivo = ("a coleta da folha e do pessoal dos gabinetes da Câmara ainda "
                  "não entrou nesta base; sem a fonte oficial coletada, não "
                  "estimamos tamanho nem custo de equipe"
                  if p["casa"] == "camara" else
                  "a base coletada do Senado não trouxe o pessoal deste gabinete")
        return aviso_nv("equipe", motivo)
    partes = []
    if equipe.get("gabinete") is not None:
        extra = (f' ({inteiro(equipe["gabineteComissionados"])} comissionados)'
                 if equipe.get("gabineteComissionados") is not None else "")
        partes.append(linha("Pessoal no gabinete", f'{inteiro(equipe["gabinete"])} pessoas{extra}'))
    if equipe.get("escritorio") is not None:
        extra = (f' ({inteiro(equipe["escritorioComissionados"])} comissionados)'
                 if equipe.get("escritorioComissionados") is not None else "")
        partes.append(linha("Pessoal no escritório de apoio",
                            f'{inteiro(equipe["escritorio"])} pessoas{extra}'))
    else:
        partes.append(linha("Pessoal no escritório de apoio",
                            "não verificado — campo ausente na fonte coletada"))
    if equipe.get("total") is not None:
        ressalva = " (soma só dos campos informados)" if equipe.get("total_parcial") else ""
        partes.append(linha("Equipe agregada conhecida",
                            f'{inteiro(equipe["total"])} pessoas{ressalva}'))
    if equipe.get("custo") is not None:
        partes.append(linha(f'Custo da equipe ({esc(equipe.get("custoPeriodo") or "ano")})',
                            brl(equipe["custo"])))
    else:
        partes.append(linha("Custo da equipe (folha)",
                            "não verificado — folha de pagamento do gabinete "
                            "ainda não coletada nesta base"))
    detalhe = p.get("equipe_detalhe") or {}
    for rotulo, campo in (("Vínculos no gabinete", "porVinculo"),
                          ("Funções no gabinete", "porFuncao")):
        valores = detalhe.get(campo)
        if isinstance(valores, dict) and valores:
            texto = "; ".join(f"{esc(k)}: {inteiro(v)}" for k, v in
                              sorted(valores.items(), key=lambda kv: -kv[1])
                              if isinstance(v, (int, float)))
            partes.append(linha(rotulo, texto))
    partes.append(f'<p class="nota">Contagem agregada, sem nome de servidor. '
                  f'Fonte: {esc(equipe.get("fonte") or "fonte oficial da Casa")}.</p>')
    return "".join(partes)


def bloco_emendas(p):
    e = p["emendas"]
    if not e:
        return aviso_nv("emendas do autor em 2026", p["emendas_motivo"])
    t = e["totais"]
    indicado_motivo = e.get("indicadoMotivo") or (
        "o arquivo de download em massa da CGU publica empenhado, liquidado e "
        "pago, mas não o valor indicado (dotação) por emenda")
    partes = []
    if e.get("totalEmendas") is not None:
        partes.append(linha("Emendas de autoria individual em 2026",
                            inteiro(e["totalEmendas"])))
    partes.append(linha("Indicado (dotação)",
                        brl(t.get("indicado")) if t.get("indicado") is not None
                        else "não verificado — " + esc(indicado_motivo)))
    for rotulo, chave in (("Empenhado", "empenhado"), ("Liquidado", "liquidado"),
                          ("Pago", "pago")):
        partes.append(linha(rotulo, brl(t.get(chave))))
    partes.append('<p class="nota">Etapas do gasto separadas, nunca somadas entre '
                  'si: empenhado é reserva, liquidado é entrega conferida e pago '
                  'é o dinheiro que saiu. Emenda é dinheiro público indicado para '
                  'um destino, não renda do parlamentar. '
                  f'Fonte: {esc(e["origem"])}.</p>')
    return "".join(partes)


def bloco_patrimonio(p):
    pat = p["patrimonio"]
    if not pat:
        return aviso_nv("patrimônio declarado ao TSE",
                        p.get("patrimonio_motivo") or
                        "sem casamento exato com candidatura na base do TSE "
                        "coletada (nome de urna pode divergir do nome parlamentar, "
                        "ou é suplente em exercício); sem casamento seguro, não "
                        "atribuímos patrimônio de outra pessoa nem estimamos valor")
    detalhe = []
    if pat.get("numeroBens") is not None:
        detalhe.append(f'{inteiro(pat["numeroBens"])} bem(ns) declarado(s)')
    if pat.get("ano"):
        detalhe.append(f'eleição de {esc(pat["ano"])}')
    if pat.get("cargo"):
        detalhe.append(f'cargo declarado: {esc(pat["cargo"])}')
    return (linha("Total de bens declarados", brl(pat["total"]))
            + f'<p class="nota">{" · ".join(detalhe) + " · " if detalhe else ""}'
              f'Fonte: {esc(pat.get("fonte") or "TSE")}. Ressalva: é o valor '
              f'declarado pelo próprio candidato ao TSE naquela eleição, pelo '
              f'custo histórico informado — não é avaliação de mercado atual nem '
              f'prova de origem dos bens.</p>')


def bloco_presenca_producao(p):
    registro = p["extra"] or {}
    partes = []
    for titulo, chaves, motivo in (
            ("Presença em sessões e votações", ("presenca", "presença"),
             "a coleta de presença e votações ainda não rodou nesta base "
             "(coleta no Actions pendente); a funcionalidade está pronta e o "
             "número entra quando a fonte oficial for coletada, sem estimativa"),
            ("Produção legislativa", ("producao", "produção", "proposicoes"),
             "a coleta de proposições e relatorias ainda não rodou nesta base "
             "(coleta no Actions pendente); contagem de projeto não mede "
             "qualidade, então nada é exibido sem a fonte completa")):
        valor = next((registro[k] for k in chaves if isinstance(registro.get(k), dict)), None)
        if valor:
            itens = "".join(linha(esc(k), esc(v)) for k, v in valor.items()
                            if isinstance(v, (int, float, str)))
            partes.append(f"<h2>{titulo}</h2>" + (itens or aviso_nv(titulo, motivo)))
        else:
            partes.append(f"<h2>{titulo}</h2>" + aviso_nv(titulo, motivo))
    return "".join(partes)


def bloco_voos(p):
    v = p["passagens"]
    if p["total"] is None:
        return aviso_nv("voos e passagens", p["motivo_sem_cota"])
    if not v["notas"]:
        corpo = ('<p class="nota">Nenhuma nota na categoria de passagens consta '
                 'na cota coletada de 2026. Isso não prova que não houve viagem: '
                 'passagem pode vir por outra rubrica da Casa — no Senado, por '
                 'exemplo, há aquisição fora da cota, listada nas camadas do '
                 'custo do mandato.</p>')
    else:
        corpo = (linha("Notas de passagens na cota em 2026", inteiro(v["notas"]))
                 + linha("Total em passagens na cota", brl(v["total"]))
                 + linha("Fatia da cota", pct(v["total"], p["total"])))
    return corpo + ('<p class="nota">Trajeto, companhia e data do voo: não '
                    'verificado — a fonte coletada traz a nota e o valor, sem o '
                    'trecho voado. Detalhe nota a nota em '
                    '<a href="notas/">todas as notas</a>.</p>')


def custo_camadas(p, referencias):
    """Custo do mandato em camadas, sem somar período com período."""
    valor_sub, periodo_sub, fonte_sub, ressalva_sub = subsidio_referencia(referencias, p["casa"])
    linhas, soma_2026, faltam = [], [], []
    if valor_sub is not None:
        linhas.append(("Subsídio (valor de referência)",
                       f"{brl(valor_sub)} / {periodo_sub}",
                       f"referência — {esc(fonte_sub)}"
                       + (f". Ressalva da coleta: {esc(ressalva_sub)}"
                          if ressalva_sub else "")))
        if periodo_sub == "ano":
            soma_2026.append(valor_sub)
        else:
            faltam.append("subsídio do ano inteiro (a referência é mensal e os "
                          "meses em exercício em 2026 não estão verificados, "
                          "então não multiplicamos)")
    else:
        linhas.append(("Subsídio", "não verificado", esc(fonte_sub)))
        faltam.append("subsídio")
    if p["total"] is not None:
        linhas.append(("Cota parlamentar medida (soma das notas de 2026)",
                       brl(p["total"]), "conferida nota a nota nesta página"))
        soma_2026.append(p["total"])
    else:
        linhas.append(("Cota parlamentar medida", "não verificado",
                       esc(p["motivo_sem_cota"])))
        faltam.append("cota medida")
    equipe = equipe_de(p)
    if equipe and equipe.get("custo") is not None:
        linhas.append(("Custo da equipe", brl(equipe["custo"]),
                       esc(equipe.get("fonte") or "")))
        if (equipe.get("custoPeriodo") or "ano") == "ano":
            soma_2026.append(equipe["custo"])
        else:
            faltam.append("custo anual da equipe (valor coletado não é anual)")
    elif equipe:
        linhas.append(("Equipe", f'{inteiro(equipe["total"])} pessoas (agregado)',
                       "custo da folha não verificado — folha ainda não coletada"))
        faltam.append("custo da equipe")
    else:
        linhas.append(("Equipe", "não verificado",
                       "pessoal do gabinete ainda não coletado nesta base"))
        faltam.append("equipe e seu custo")
    verba = referencia_por_id(referencias, "verba-gabinete", p["casa"])
    if verba and isinstance(verba.get("valorMensal"), (int, float)):
        linhas.append(("Verba de gabinete para a equipe (teto de referência)",
                       f"{brl(verba['valorMensal'])} / mês",
                       "teto de referência, não gasto deste gabinete — "
                       + esc(verba.get("statusVerificacao") or verba.get("fonte") or "")
                       + "; não entra na soma"))
    aux_ref = referencia_por_id(referencias, "auxilio-moradia", p["casa"])
    aux_ref_txt = ""
    if aux_ref and isinstance(aux_ref.get("valorMensal"), (int, float)):
        aux_ref_txt = (f" Valor de referência do auxílio: "
                       f"{brl(aux_ref['valorMensal'])} / mês "
                       f"({esc(aux_ref.get('statusVerificacao') or 'confirmar na Casa')}); "
                       f"referência não é recebimento individual.")
    # benefícios e extras
    if p["casa"] == "senado" and p["senado"]:
        beneficios = p["senado"].get("beneficios") or {}
        extras = p["senado"].get("gastosExtras") or {}
        total_extras = round(sum(v for v in extras.values()
                                 if isinstance(v, (int, float))), 2)
        linhas.append(("Auxílio-moradia / imóvel funcional",
                       esc(beneficios.get("auxilioMoradia") or "não verificado")
                       + " / imóvel funcional: "
                       + esc(beneficios.get("imovelFuncional") or "não verificado"),
                       "situação declarada na fonte; valor do auxílio, quando "
                       "usado, não veio separado na coleta" + aux_ref_txt))
        if beneficios.get("auxilioMoradia") == "Utilizou":
            faltam.append("valor do auxílio-moradia")
        if extras:
            detalhe = "; ".join(f"{esc(k)}: {brl(v)}" for k, v in
                                sorted(extras.items(), key=lambda kv: -(kv[1] or 0))
                                if isinstance(v, (int, float)))
            linhas.append(("Gastos fora da cota registrados pela fonte em 2026 "
                           "(diárias, correios, passagens etc.)",
                           brl(total_extras), detalhe))
            if p["total"] is not None or total_extras:
                soma_2026.append(total_extras)
    else:
        moradia = p["grupos"].get("Auxílio-moradia")
        if moradia:
            linhas.append(("Complementação de auxílio-moradia dentro da cota",
                           brl(moradia),
                           "já está dentro da cota medida acima — não soma de novo"))
        else:
            linhas.append(("Auxílio-moradia",
                           "sem nota nessa categoria na cota coletada",
                           "benefício fora da cota não verificado nesta base"
                           + aux_ref_txt))
            faltam.append("auxílio-moradia fora da cota")
        linhas.append(("Gastos fora da cota (diárias, passagens da Casa etc.)",
                       "não verificado",
                       "a coleta da Câmara nesta base cobre a CEAP; rubricas "
                       "fora da cota ainda não foram coletadas"))
        faltam.append("gastos fora da cota")
    tabela = ('<div class="rolagem"><table><tr><th>Camada</th>'
              '<th class="valor">Valor</th><th>Situação</th></tr>' + "".join(
                  f'<tr><td>{esc(rot)}</td><td class="valor">{valor}</td>'
                  f'<td>{sit}</td></tr>' for rot, valor, sit in linhas)
              + "</table></div>")
    if soma_2026:
        total_txt = (f'<p class="cota">Soma declarada das camadas de 2026 '
                     f'conferidas: <b>{brl(round(sum(soma_2026), 2))}</b></p>')
    else:
        total_txt = '<p class="cota">Soma das camadas: <b>não verificado</b></p>'
    falta_txt = ("<p class='nota'><b>O que falta para o custo completo:</b> "
                 + esc("; ".join(faltam)) + ". Por isso a soma acima é parcial e "
                 "declarada camada a camada — nunca um total fechado disfarçado. "
                 "Períodos diferentes não são somados: subsídio mensal não entra "
                 "na soma do ano sem os meses em exercício verificados.</p>"
                 if faltam else
                 "<p class='nota'>Todas as camadas acima estão conferidas para "
                 "2026.</p>")
    return tabela + total_txt + falta_txt


def pagina_ficha(p, medias, coletas, referencias):
    prefixo = "../../"
    media = p["media_casa"]
    rotulo_media = ("média por deputado federal com cota coletada em 2026"
                    if p["casa"] == "camara" else
                    "média por senador com cota coletada em 2026")
    partes = [subnav(prefixo, p["pasta_url"] + "/"),
              f'<p class="meta">{esc(p["cargo"])} · {esc(p["casa_label"])} · '
              f'<a href="../../uf/{p["uf"].lower()}/">{esc(p["uf"])}</a>'
              + (f' · {esc(p["partido"])}' if p.get("partido") else "") + "</p>"]
    foto_html = (f'<img class="foto-grande" src="{esc(p["foto"])}" alt="Foto oficial de '
                 f'{esc(p["nome"])}" loading="lazy" '
                 f'onerror="this.style.display=\'none\'">' if p.get("foto") else "")
    partes.append(f'<div class="ficha-topo">{foto_html}<div>'
                  f'<p class="eyebrow">{esc(p["cargo"])} · {esc(p["uf"])}'
                  + (f' · {esc(p["partido"])}' if p.get("partido") else "") + '</p>'
                  f"<h1>{esc(p['nome'])}</h1>"
                  + compartilhar(p["nome"]) + "</div></div>")
    if p["total"] is not None:
        pos = (f'{p["posicao"]}º de {medias[p["casa"]]["com_cota"]} com cota coletada'
               if p["posicao"] else "não verificado")
        partes.append('<div class="contadores">'
                      + contador(p["total"],
                                 f'<b>cota em 2026</b>, soma de {inteiro(len(p["notas"]))} '
                                 f'notas lidas uma a uma', "moeda")
                      + contador(media, f'<b>{esc(rotulo_media)}</b> — a régua ao lado, sempre',
                                 "moeda")
                      + contador(p["total"] / media if media else None,
                                 "<b>vezes a média da Casa</b>; teto varia por estado — "
                                 "sinal de atenção, não irregularidade",
                                 texto_final=vezes(p["total"], media))
                      + contador(p["posicao"],
                                 f'<b>posição</b> na {esc(p["casa_label"])} pelo uso da cota '
                                 f'({esc(pos)})',
                                 texto_final=(f'{p["posicao"]}º' if p["posicao"]
                                              else "não verificado"))
                      + "</div>")
        partes.append('<div class="botoes">'
                      '<a class="principal" href="notas/">Todas as notas</a>'
                      '<a href="notas.csv">Baixar notas em CSV</a>'
                      f'<a href="../../comparar/?a={esc(p["pasta_url"] + "/" + p["slug"])}">'
                      'Comparar com outro parlamentar</a></div>')
        # conferência / divergência
        if p["declarado"] is not None:
            dif = round(p["total"] - p["declarado"], 2)
            if dif == 0:
                partes.append(f'<div class="aviso"><b>Conferência:</b> a soma das '
                              f'{inteiro(len(p["notas"]))} notas lidas ({brl(p["total"])}) '
                              f'fecha com o total declarado pela fonte oficial '
                              f'({brl(p["declarado"])}), sem divergência.</div>')
            else:
                partes.append(f'<div class="aviso"><b>Divergência na fonte, sem '
                              f'ajuste:</b> a soma das {inteiro(len(p["notas"]))} notas '
                              f'lidas é {brl(p["total"])} e o total declarado pela '
                              f'fonte oficial é {brl(p["declarado"])} — diferença de '
                              f'{brl(abs(dif))}. Os dois números ficam visíveis até '
                              f'a fonte esclarecer; nenhuma média desta página '
                              f'esconde a diferença.</div>')
        else:
            partes.append('<div class="aviso"><b>Conferência:</b> a fonte oficial '
                          'não publica total declarado por parlamentar neste '
                          'arquivo, então a conferência é interna: soma das notas '
                          'contra soma das categorias, sem divergência na base '
                          'coletada. Total declarado pela fonte: não verificado — '
                          'o arquivo anual não traz esse campo.</div>')
    else:
        partes.append('<p class="cota">Cota em 2026: <b>não verificado</b></p>')
        partes.append(aviso_nv("cota", p["motivo_sem_cota"]))
        partes.append(f'<p class="nota">Régua da Casa mesmo assim: a {rotulo_media} '
                      f'é <b>{brl(media)}</b>. Sem cota coletada, este parlamentar '
                      f'fica fora do ranking — posição não é estimada.</p>')

    partes.append("<h2>Custo do mandato em camadas</h2>")
    partes.append('<p class="nota">Mandato não custa só a cota. Abaixo, cada camada '
                  'com o seu período e a sua situação; a soma só junta camadas '
                  'conferidas do mesmo ano e lista o que falta.</p>')
    partes.append(custo_camadas(p, referencias))

    if p["total"] is not None and p["categorias"]:
        paleta = ["#f5c842", "#3987e5", "#2bb3a3", "#e8a020", "#7aa2c8",
                  "#199e70", "#c98500", "#8b95aa", "#ff8a5c", "#b388ff"]
        positivas = [(c, v) for c, v in p["categorias"] if v > 0]
        soma_pos = sum(v for _, v in positivas) or 1
        fatias, acumulado = [], 0.0
        for i, (_c, v) in enumerate(positivas):
            ini = acumulado / soma_pos * 360
            acumulado += v
            fim = acumulado / soma_pos * 360
            fatias.append(f"{paleta[i % len(paleta)]} {ini:.1f}deg {fim:.1f}deg")
        legenda = "".join(
            f'<div class="linha"><span><span class="ponto-cat" '
            f'style="background:{paleta[i % len(paleta)]}"></span>{esc(cat)} '
            f'<span class="meta">({pct(v, p["total"])})</span></span><b>{brl(v)}</b></div>'
            for i, (cat, v) in enumerate(p["categorias"]))
        partes.append("<h2>Onde a cota foi usada</h2>"
                      '<div class="donut-wrap">'
                      f'<div class="donut" role="img" aria-label="Distribuição da cota '
                      f'por categoria" style="background:conic-gradient('
                      f'{", ".join(fatias)})"></div>'
                      f'<div class="donut-legenda">{legenda}</div></div>'
                      '<p class="meta">Percentual sobre a cota total de 2026; '
                      'estorno (valor negativo) fica na legenda e fora do gráfico.</p>')
        # série mensal
        teto = max(p["mensal"]) or 1
        colunas = "".join(
            f'<div class="mes" title="{MESES[i]}: {brl(v)} em {p["mensal_n"][i]} notas">'
            f'<div class="col" style="height:{max(2, v / teto * 100) if v > 0 else 2:.1f}%"></div>'
            f'<div class="rot">{MESES[i]}</div></div>'
            for i, v in enumerate(p["mensal"]))
        partes.append("<h2>Mês a mês em 2026</h2>"
                      f'<div class="meses">{colunas}</div>'
                      + "".join(linha(f'{MESES[i].capitalize()} · {p["mensal_n"][i]} notas',
                                      brl(v)) for i, v in enumerate(p["mensal"]))
                      + (f'<p class="nota">{inteiro(p["sem_data"])} nota(s) sem data '
                         f'válida de 2026 na fonte, fora da série mensal e dentro '
                         f'do total.</p>' if p["sem_data"] else ""))
        # fornecedores
        top = p["fornecedores"][:10]
        soma_top = sum(r["valor"] for r in top)
        maior = top[0]["valor"] if top else 0
        partes.append("<h2>Quem mais recebeu da cota</h2>")
        partes.append("".join(
            f'<div class="linha"><span>{esc(r["nome"])}'
            + (f' <span class="meta">{esc(r["cnpj"])}</span>' if r["cnpj"] else "")
            + f' <span class="meta">· {inteiro(r["notas"])} nota(s) · '
              f'{pct(r["valor"], p["total"])}</span></span><b>{brl(r["valor"])}</b></div>'
            for r in top))
        partes.append(f'<p class="nota">Concentração: o maior fornecedor responde '
                      f'por {pct(maior, p["total"])} da cota e os 10 maiores por '
                      f'{pct(soma_top, p["total"])}. Concentração alta é sinal de '
                      f'atenção para olhar as notas — pode ter explicação legítima, '
                      f'como um único contrato de divulgação, e não é, por si, '
                      f'irregularidade. Lista completa em '
                      f'<a href="notas/">todas as notas</a>.</p>')

    partes.append("<h2>Emendas do autor em 2026</h2>" + bloco_emendas(p))
    partes.append("<h2>Patrimônio declarado</h2>" + bloco_patrimonio(p))
    partes.append("<h2>Equipe do gabinete</h2>" + bloco_equipe(p))
    partes.append(bloco_presenca_producao(p))
    partes.append("<h2>Voos e passagens</h2>" + bloco_voos(p))
    if p.get("url_oficial"):
        partes.append(f'<p class="nota">Fonte oficial: <a href="{esc(p["url_oficial"])}" '
                      f'target="_blank" rel="noopener">página do parlamentar na Casa</a>. '
                      f'Veja também <a href="../../ranking/">ranking</a>, '
                      f'<a href="../../voos/">voos</a> e '
                      f'<a href="../../equipes/">equipes</a>.</p>')
    return montar(p["nome"], "".join(partes), rodape_padrao(coletas),
                  prefixo, ativo="deputados" if p["casa"] == "camara" else "senadores")


def gravar_csv(pasta, notas):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["data", "categoria", "fornecedor", "cnpj", "valor",
                "documento", "url_nota_fiscal"])
    for n in notas:
        w.writerow([n.get("data") or "", n.get("categoria") or "",
                    fornecedor_publico(n.get("fornecedor")),
                    documento_publico(n.get("cnpj") or n.get("cnpjCpf")) or "",
                    f"{n.get('valor') or 0:.2f}".replace(".", ","),
                    _NOME_RESERVADO.sub("(nome omitido)",
                                        _CPF_FORMATADO.sub("(omitido)", n.get("doc") or "")),
                    url_segura(n.get("urlNotaFiscal")) or ""])
    (pasta / "notas.csv").write_text(buf.getvalue(), encoding="utf-8")


def pagina_notas(p, coletas):
    prefixo = "../../../"
    notas = p["notas"]
    meses = sorted({str(n.get("data"))[:7] for n in notas
                    if len(str(n.get("data") or "")) >= 7})
    opcoes_mes = '<option value="">Todos os meses</option>' + "".join(
        f'<option value="{esc(m)}">{MESES[int(m[5:7]) - 1]}/{m[:4]}</option>'
        if m[5:7].isdigit() and 1 <= int(m[5:7]) <= 12 else
        f'<option value="{esc(m)}">{esc(m)}</option>' for m in meses)
    linhas = []
    for n in notas:
        valor = n.get("valor") or 0
        fornecedor = fornecedor_publico(n.get("fornecedor"))
        cnpj = documento_publico(n.get("cnpj") or n.get("cnpjCpf"))
        url_nota = url_segura(n.get("urlNotaFiscal"))
        busca = norm(fornecedor + " " + (n.get("categoria") or "") + " " + (cnpj or ""))
        linhas.append(
            f'<tr data-mes="{esc(str(n.get("data") or "")[:7])}" data-valor="{valor}" '
            f'data-data="{esc(str(n.get("data") or ""))}" data-busca="{esc(busca)}">'
            f'<td>{data_br(n.get("data"))}</td>'
            f'<td>{esc((n.get("categoria") or "Sem categoria na fonte").strip().rstrip("."))}</td>'
            f'<td>{esc(fornecedor)}'
            + (f' <span class="meta">{esc(cnpj)}</span>' if cnpj else "")
            + (f' · <a href="{esc(url_nota)}" target="_blank" rel="noopener">ver nota</a>'
               if url_nota else "")
            + (' <span class="selo-estorno">estorno</span>' if valor < 0 else "")
            + f'</td><td class="valor{" neg" if valor < 0 else ""}">{brl(valor)}</td></tr>')
    estornos = sum(1 for n in notas if (n.get("valor") or 0) < 0)
    corpo = (subnav(prefixo, p["pasta_url"] + "/")
             + f'<p class="meta"><a href="../">{esc(p["nome"])}</a> · {esc(p["casa_label"])}'
               f' · {esc(p["uf"])}' + (f' · {esc(p["partido"])}' if p.get("partido") else "")
               + "</p>"
             + f'<h1>Todas as notas de {esc(p["nome"])}</h1>'
             + f'<p class="nota">{inteiro(len(notas))} notas da cota em 2026, somando '
               f'<b>{brl(p["total"])}</b> (média da Casa: {brl(p["media_casa"])}). '
               f'Estornos e valores negativos ficam visíveis'
               + (f' — são {inteiro(estornos)} nesta lista' if estornos else "")
               + '. Filtre por mês, busque o fornecedor ou ordene por valor e data. '
                 'Documento do fornecedor só aparece quando é CNPJ; CPF nunca é '
                 'publicado.</p>'
             + '<div class="botoes"><a href="../">Voltar à ficha</a>'
               '<a href="../notas.csv">Baixar CSV</a></div>'
             + '<div class="filtros">'
               f'<label>Mês<select id="f-mes">{opcoes_mes}</select></label>'
               '<label>Buscar fornecedor ou categoria'
               '<input id="f-busca" type="search" placeholder="ex.: gráfica"></label>'
               '<label>Ordenar<select id="f-ordem">'
               '<option value="data-desc">Data, mais recente</option>'
               '<option value="data-asc">Data, mais antiga</option>'
               '<option value="valor-desc">Valor, maior</option>'
               '<option value="valor-asc">Valor, menor (estornos primeiro)</option>'
               '</select></label></div>'
             + '<p class="meta" id="f-contador" aria-live="polite"></p>'
             + '<div class="rolagem"><table id="t-notas"><thead><tr><th>Data</th>'
               '<th>Categoria</th><th>Fornecedor</th><th class="valor">Valor</th>'
               '</tr></thead><tbody>' + "".join(linhas) + "</tbody></table></div>"
             + "<script>(function(){var mes=document.getElementById('f-mes'),"
               "busca=document.getElementById('f-busca'),ordem=document.getElementById('f-ordem'),"
               "corpo=document.querySelector('#t-notas tbody'),"
               "linhas=Array.prototype.slice.call(corpo.rows),"
               "contador=document.getElementById('f-contador');"
               "function norm(s){return s.normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase()}"
               "function aplicar(){var m=mes.value,q=norm(busca.value.trim()),vis=0,soma=0;"
               "linhas.forEach(function(tr){var ok=(!m||tr.dataset.mes===m)&&"
               "(!q||tr.dataset.busca.indexOf(q)>-1);tr.style.display=ok?'':'none';"
               "if(ok){vis++;soma+=parseFloat(tr.dataset.valor)||0}});"
               "contador.textContent=vis+' nota(s) no filtro · soma do filtro: R$ '+"
               "soma.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});"
               "var o=ordem.value;linhas.slice().sort(function(a,b){"
               "if(o==='valor-desc')return b.dataset.valor-a.dataset.valor;"
               "if(o==='valor-asc')return a.dataset.valor-b.dataset.valor;"
               "if(o==='data-asc')return a.dataset.data<b.dataset.data?-1:1;"
               "return a.dataset.data>b.dataset.data?-1:1}).forEach(function(tr){corpo.appendChild(tr)})}"
               "[mes,busca,ordem].forEach(function(el){el.addEventListener('input',aplicar);"
               "el.addEventListener('change',aplicar)});aplicar()})();</script>")
    return montar(f"Notas de {p['nome']}", corpo, rodape_padrao(coletas), prefixo,
                  ativo="deputados" if p["casa"] == "camara" else "senadores")


def indice_publico(pessoas):
    """Índice enxuto p/ comparar/busca (site/parlamentares.json e embutido)."""
    indice = []
    for p in pessoas:
        equipe = equipe_de(p)
        indice.append({
            "id": f"{p['pasta_url']}/{p['slug']}", "nome": p["nome"],
            "casa": p["casa"], "casaLabel": p["casa_label"], "cargo": p["cargo"],
            "partido": p.get("partido"), "uf": p["uf"], "foto": p.get("foto"),
            "url": p["url"], "cota": p["total"], "mediaCasa": p["media_casa"],
            "multiplo": round(p["total"] / p["media_casa"], 4)
            if p["total"] is not None and p["media_casa"] else None,
            "posicao": p["posicao"], "notas": len(p["notas"]),
            "categorias": p["grupos"],
            "emendas": ({"totalEmendas": p["emendas"].get("totalEmendas"),
                         **p["emendas"]["totais"]} if p["emendas"] else None),
            "patrimonio": p["patrimonio"],
            "equipe": ({"gabinete": equipe.get("gabinete"),
                        "escritorio": equipe.get("escritorio"),
                        "total": equipe.get("total"),
                        "custo": equipe.get("custo")} if equipe else None),
            "passagens": p["passagens"],
        })
    return indice


def pagina_album(pessoas, casa, medias, coletas):
    prefixo = "../"
    da_casa = [p for p in pessoas if p["casa"] == casa]
    ordenados = sorted(da_casa, key=lambda p: (p["total"] is None, -(p["total"] or 0)))
    ufs = sorted({p["uf"] for p in da_casa})
    partidos = sorted({p["partido"] for p in da_casa if p.get("partido")})
    outra = "senadores" if casa == "camara" else "deputados"
    rotulo_outra = "Senadores" if casa == "camara" else "Deputados federais"
    titulo = "Deputados federais" if casa == "camara" else "Senadores"
    cards = []
    for p in ordenados:
        foto = (f'<img src="{esc(p["foto"])}" alt="" loading="lazy" '
                f'onerror="this.style.display=\'none\'">' if p.get("foto") else "<span></span>")
        pos = f'<span class="pos">{p["posicao"]}º</span>' if p["posicao"] else \
            '<span class="pos">não verificado</span>'
        valor = (f'<div class="valor">{brl(p["total"])}</div>'
                 f'<div class="meta">{vezes(p["total"], p["media_casa"])} a média da Casa '
                 f'({brl(p["media_casa"])}) · {inteiro(len(p["notas"]))} notas</div>'
                 if p["total"] is not None else
                 '<div class="valor">não verificado</div>'
                 '<div class="meta">sem cota coletada — motivo na ficha</div>')
        cards.append(
            f'<a class="pcard" href="{esc(p["slug"])}/" data-uf="{esc(p["uf"])}" '
            f'data-partido="{esc(p.get("partido") or "")}" '
            f'data-busca="{esc(norm(p["nome"]))}">'
            f'<div class="topo">{foto}{pos}</div>'
            f'<div class="nome">{esc(p["nome"])}</div>'
            f'<div class="meta">{esc(p.get("partido") or "partido não informado")} · '
            f'{esc(p["uf"])}</div>{valor}</a>')
    corpo = (subnav(prefixo, ("deputados" if casa == "camara" else "senadores") + "/")
             + f"<h1>{titulo}</h1>"
             + f'<p class="nota">{inteiro(len(da_casa))} parlamentares na base; cota '
               f'detalhada coletada para {inteiro(medias[casa]["com_cota"])}, com média '
               f'de <b>{brl(medias[casa]["media"])}</b> por parlamentar com cota em '
               f'2026. Quem está sem cota coletada aparece como "não verificado", '
               f'com o motivo na ficha — nunca como zero e nunca fora da lista. '
               f'Posição é sinal de atenção para olhar as notas, não irregularidade: '
               f'o teto da cota varia por estado.</p>'
             + '<div class="contadores">'
             + contador(medias[casa]["media"],
                        '<b>média por parlamentar</b> com cota coletada em 2026', "moeda")
             + contador(medias[casa]["com_cota"],
                        f'<b>com cota detalhada</b> de {inteiro(len(da_casa))} na base')
             + contador(sum(len(p["notas"]) for p in da_casa),
                        '<b>notas</b> lidas uma a uma nesta Casa')
             + '</div>'
             + f'<div class="botoes"><a class="principal" href="../{outra}/">'
               f'Ver {rotulo_outra}</a><a href="../ranking/">Ranking das duas Casas</a>'
               f'<a href="../comparar/">Comparar parlamentares</a></div>'
             + '<div class="filtros">'
               '<label>Buscar<input id="a-busca" type="search" placeholder="nome"></label>'
               '<label>UF<select id="a-uf"><option value="">Todas</option>'
             + "".join(f'<option>{esc(u)}</option>' for u in ufs) + "</select></label>"
               '<label>Partido<select id="a-partido"><option value="">Todos</option>'
             + "".join(f'<option>{esc(x)}</option>' for x in partidos)
             + '</select></label></div>'
             + '<p class="meta" id="a-contador" aria-live="polite"></p>'
             + '<div class="album">' + "".join(cards) + "</div>"
             + "<script>(function(){var busca=document.getElementById('a-busca'),"
               "uf=document.getElementById('a-uf'),partido=document.getElementById('a-partido'),"
               "cards=Array.prototype.slice.call(document.querySelectorAll('.pcard')),"
               "contador=document.getElementById('a-contador');"
               "function norm(s){return s.normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase()}"
               "function aplicar(){var q=norm(busca.value.trim()),vis=0;"
               "cards.forEach(function(c){var ok=(!q||c.dataset.busca.indexOf(q)>-1)&&"
               "(!uf.value||c.dataset.uf===uf.value)&&"
               "(!partido.value||c.dataset.partido===partido.value);"
               "c.style.display=ok?'':'none';if(ok)vis++});"
               "contador.textContent=vis+' parlamentar(es) no filtro'}"
               "[busca,uf,partido].forEach(function(el){el.addEventListener('input',aplicar);"
               "el.addEventListener('change',aplicar)});aplicar()})();</script>")
    return montar(titulo, corpo, rodape_padrao(coletas), prefixo,
                  ativo="deputados" if casa == "camara" else "senadores")


def pagina_ranking(pessoas, medias, coletas):
    prefixo = "../"
    indice = [i for i in indice_publico(pessoas) if i["cota"] is not None]
    sem = [p for p in pessoas if p["total"] is None]
    ufs = sorted({p["uf"] for p in pessoas})
    partidos = sorted({p["partido"] for p in pessoas if p.get("partido")})
    dados_js = json.dumps(indice, ensure_ascii=False).replace("</", "<\\/")
    corpo = (subnav(prefixo, "ranking/")
             + "<h1>Ranking da cota em 2026</h1>"
             + '<p class="nota">Deputados e senadores no mesmo ranking, sempre com '
               'a média da própria Casa ao lado — as cotas têm tetos diferentes e '
               'o teto varia por estado, então posição é sinal de atenção para '
               'olhar as notas, não irregularidade. Filtre por Casa, UF, partido '
               'ou categoria de gasto; na categoria, o valor e a média são os da '
               'categoria no recorte escolhido.</p>'
             + '<div class="grade">'
             + cartao(brl(medias["camara"]["media"]),
                      f'média por deputado com cota coletada '
                      f'({inteiro(medias["camara"]["com_cota"])} deputados)')
             + cartao(brl(medias["senado"]["media"]),
                      f'média por senador com cota coletada '
                      f'({inteiro(medias["senado"]["com_cota"])} senadores)')
             + '<div class="cartao"><div class="num" id="r-maior">—</div>'
               '<div class="rot" id="r-maior-rot">maior valor no recorte</div></div>'
             + '<div class="cartao"><div class="num" id="r-menor">—</div>'
               '<div class="rot" id="r-menor-rot">menor valor no recorte</div></div>'
             + "</div>"
             + '<div class="filtros">'
               '<label>Casa<select id="r-casa"><option value="">As duas</option>'
               '<option value="camara">Câmara dos Deputados</option>'
               '<option value="senado">Senado Federal</option></select></label>'
               '<label>UF<select id="r-uf"><option value="">Todas</option>'
             + "".join(f"<option>{esc(u)}</option>" for u in ufs) + "</select></label>"
               '<label>Partido<select id="r-partido"><option value="">Todos</option>'
             + "".join(f"<option>{esc(x)}</option>" for x in partidos) + "</select></label>"
               '<label>Categoria<select id="r-categoria">'
               '<option value="">Cota total</option>'
             + "".join(f"<option>{esc(g)}</option>" for g in GRUPOS)
             + '</select></label></div>'
             + '<p class="meta" id="r-contador" aria-live="polite"></p>'
             + '<div class="rolagem"><table><thead><tr><th>#</th><th>Parlamentar</th>'
               '<th class="valor" id="r-col-valor">Cota 2026</th>'
               '<th class="valor">Média da Casa</th><th class="valor">Vezes a média</th>'
               '</tr></thead><tbody id="r-corpo"></tbody></table></div>'
             + (f'<div class="aviso"><b>Fora do ranking, como "não verificado":</b> '
                + esc(", ".join(f'{p["nome"]} ({p["uf"]})' for p in sem))
                + '. Sem cota coletada, posição não é estimada nem tratada como zero.</div>'
                if sem else "")
             + '<p class="nota">Categorias agrupadas por nós para comparar as duas '
               'Casas, apesar dos nomes diferentes nas fontes: '
               + esc(", ".join(GRUPOS)) + '. O nome original de cada categoria '
               'está na ficha de cada parlamentar.</p>'
             + f"<script>var DADOS={dados_js};"
               "var casa=document.getElementById('r-casa'),uf=document.getElementById('r-uf'),"
               "partido=document.getElementById('r-partido'),categoria=document.getElementById('r-categoria'),"
               "corpo=document.getElementById('r-corpo'),contador=document.getElementById('r-contador');"
               "function brl(v){return v==null?'não verificado':v.toLocaleString('pt-BR',"
               "{style:'currency',currency:'BRL'})}"
               "function esc(s){return String(s==null?'':s).replace(/[&<>\"']/g,function(c){"
               "return {'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'}[c]})}"
               "function aplicar(){var cat=categoria.value;"
               "var lista=DADOS.filter(function(p){return (!casa.value||p.casa===casa.value)&&"
               "(!uf.value||p.uf===uf.value)&&(!partido.value||p.partido===partido.value)});"
               "lista.forEach(function(p){p._valor=cat?(p.categorias[cat]||0):p.cota});"
               "if(cat)lista=lista.filter(function(p){return p._valor!==0});"
               "lista.sort(function(a,b){return b._valor-a._valor});"
               "var medias={};['camara','senado'].forEach(function(c){"
               "var daCasa=lista.filter(function(p){return p.casa===c});"
               "medias[c]=cat?(daCasa.length?daCasa.reduce(function(s,p){return s+p._valor},0)/daCasa.length:null)"
               ":(daCasa.length?daCasa[0].mediaCasa:null)});"
               "document.getElementById('r-col-valor').textContent=cat?cat+' em 2026':'Cota 2026';"
               "corpo.innerHTML=lista.map(function(p,i){var m=medias[p.casa];"
               "return '<tr><td>'+(i+1)+'</td><td><a href=\"../'+p.url+'\">'+esc(p.nome)+'</a> '"
               "+'<span class=\"selo-casa selo-'+p.casa+'\">'+(p.casa==='camara'?'Câmara':'Senado')+'</span> '"
               "+'<span class=\"meta\">'+esc(p.uf)+' · '+esc(p.partido||'')+'</span></td>'"
               "+'<td class=\"valor\">'+brl(p._valor)+'</td>'"
               "+'<td class=\"valor meta\">'+brl(m)+'</td>'"
               "+'<td class=\"valor\">'+(m?(p._valor/m).toFixed(2).replace('.',',')+'x':'não verificado')+'</td></tr>'}).join('');"
               "contador.textContent=lista.length+' parlamentar(es) no recorte';"
               "function extremo(id,rotId,p,rot){var el=document.getElementById(id),r=document.getElementById(rotId);"
               "if(!p){el.textContent='não verificado';r.textContent=rot+' — recorte vazio';return}"
               "el.textContent=brl(p._valor);r.textContent=rot+': '+p.nome+' ('+p.uf+')'}"
               "extremo('r-maior','r-maior-rot',lista[0],'maior valor no recorte');"
               "extremo('r-menor','r-menor-rot',lista[lista.length-1],'menor valor no recorte')}"
               "[casa,uf,partido,categoria].forEach(function(el){el.addEventListener('change',aplicar)});"
               "aplicar();</script>")
    return montar("Ranking da cota 2026", corpo, rodape_padrao(coletas), prefixo,
                  ativo="ranking")


def pagina_comparar(pessoas, coletas):
    prefixo = "../"
    indice = indice_publico(pessoas)
    dados_js = json.dumps(indice, ensure_ascii=False).replace("</", "<\\/")
    corpo = (subnav(prefixo, "comparar/")
             + "<h1>Comparar parlamentares</h1>"
             + '<p class="nota">Escolha dois parlamentares — da mesma Casa ou de '
               'Casas diferentes — e compare cota, categorias, emendas, '
               'patrimônio, equipe e passagens lado a lado. O que a base ainda '
               'não coletou aparece como "não verificado", nunca como zero. '
               'Cota maior é sinal de atenção para olhar as notas, não '
               'irregularidade: o teto varia por estado e por Casa.</p>'
             + '<div class="comparar-grade">'
               '<div class="filtros"><label>Parlamentar A<select id="c-a"></select></label></div>'
               '<div class="filtros"><label>Parlamentar B<select id="c-b"></select></label></div>'
               '</div><div id="c-resultado"></div>'
             + f"<script>var DADOS={dados_js};"
               "var selA=document.getElementById('c-a'),selB=document.getElementById('c-b'),"
               "saida=document.getElementById('c-resultado');"
               "function brl(v){return v==null?'não verificado':v.toLocaleString('pt-BR',"
               "{style:'currency',currency:'BRL'})}"
               "function esc(s){return String(s==null?'':s).replace(/[&<>\"']/g,function(c){"
               "return {'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'}[c]})}"
               "['camara','senado'].forEach(function(casa){"
               "[selA,selB].forEach(function(sel){var g=document.createElement('optgroup');"
               "g.label=casa==='camara'?'Câmara dos Deputados':'Senado Federal';"
               "DADOS.filter(function(p){return p.casa===casa})"
               ".sort(function(a,b){return a.nome<b.nome?-1:1})"
               ".forEach(function(p){var o=document.createElement('option');o.value=p.id;"
               "o.textContent=p.nome+' ('+(p.partido||'sem partido')+'/'+p.uf+')';g.appendChild(o)});"
               "sel.appendChild(g)})});"
               "function porId(id){return DADOS.filter(function(p){return p.id===id})[0]}"
               "function linha(rot,a,b){return '<tr><td>'+rot+'</td><td class=\"valor\">'+a+'</td>"
               "<td class=\"valor\">'+b+'</td></tr>'}"
               "function emendas(p){if(!p.emendas)return 'não verificado';"
               "return 'empenhado '+brl(p.emendas.empenhado)+'<br>liquidado '+brl(p.emendas.liquidado)"
               "+'<br>pago '+brl(p.emendas.pago)+'<br>indicado '+brl(p.emendas.indicado)}"
               "function patrimonio(p){if(!p.patrimonio)return 'não verificado';"
               "return brl(p.patrimonio.total)+(p.patrimonio.ano?' ('+p.patrimonio.ano+')':'')}"
               "function equipe(p){if(!p.equipe)return 'não verificado';"
               "return (p.equipe.total==null?'não verificado':p.equipe.total+' pessoas')"
               "+'<br>custo: '+brl(p.equipe.custo)}"
               "function voos(p){if(!p.passagens||!p.passagens.notas)return 'sem nota de passagens na cota coletada';"
               "return p.passagens.notas+' nota(s) · '+brl(p.passagens.total)}"
               "function render(){var a=porId(selA.value),b=porId(selB.value);if(!a||!b)return;"
               "var cats={};[a,b].forEach(function(p){Object.keys(p.categorias).forEach(function(k){cats[k]=1})});"
               "var linhasCats=Object.keys(cats).sort().map(function(k){"
               "return linha(esc(k),brl(a.categorias[k]||0),brl(b.categorias[k]||0))}).join('');"
               "saida.innerHTML='<div class=\"rolagem\"><table><thead><tr><th></th>'"
               "+'<th class=\"valor\"><a href=\"../'+a.url+'\">'+esc(a.nome)+'</a><br>"
               "<span class=\"meta\">'+esc(a.cargo)+' · '+esc(a.partido||'')+'/'+esc(a.uf)+'</span></th>'"
               "+'<th class=\"valor\"><a href=\"../'+b.url+'\">'+esc(b.nome)+'</a><br>"
               "<span class=\"meta\">'+esc(b.cargo)+' · '+esc(b.partido||'')+'/'+esc(b.uf)+'</span></th></tr></thead><tbody>'"
               "+linha('Cota em 2026',brl(a.cota),brl(b.cota))"
               "+linha('Média da Casa',brl(a.mediaCasa),brl(b.mediaCasa))"
               "+linha('Vezes a média',a.multiplo==null?'não verificado':a.multiplo.toFixed(2).replace('.',',')+'x',"
               "b.multiplo==null?'não verificado':b.multiplo.toFixed(2).replace('.',',')+'x')"
               "+linha('Posição na Casa',a.posicao?a.posicao+'º':'não verificado',"
               "b.posicao?b.posicao+'º':'não verificado')"
               "+linha('Notas lidas',a.notas,b.notas)"
               "+linhasCats"
               "+linha('Emendas 2026 (etapas separadas)',emendas(a),emendas(b))"
               "+linha('Patrimônio declarado ao TSE',patrimonio(a),patrimonio(b))"
               "+linha('Equipe agregada',equipe(a),equipe(b))"
               "+linha('Passagens na cota',voos(a),voos(b))"
               "+'</tbody></table></div>'"
               "+'<p class=\"nota\">Categoria zerada aqui significa nenhuma nota naquela '"
               "+'categoria na cota coletada. Emenda não é renda do parlamentar e as etapas '"
               "+'nunca são somadas entre si.</p>';"
               "var u=new URL(location.href);u.searchParams.set('a',a.id);u.searchParams.set('b',b.id);"
               "history.replaceState(null,'',u)}"
               "var params=new URLSearchParams(location.search);"
               "var comCota=DADOS.filter(function(p){return p.cota!=null})"
               ".sort(function(x,y){return y.cota-x.cota});"
               "selA.value=params.get('a')&&porId(params.get('a'))?params.get('a'):(comCota[0]||DADOS[0]).id;"
               "selB.value=params.get('b')&&porId(params.get('b'))?params.get('b'):"
               "(comCota.filter(function(p){return p.casa!==porId(selA.value).casa})[0]||comCota[1]||DADOS[1]).id;"
               "[selA,selB].forEach(function(sel){sel.addEventListener('change',render)});render();</script>")
    return montar("Comparar parlamentares", corpo, rodape_padrao(coletas), prefixo)


def tabela_parlamentares(itens, prefixo, colunas):
    """itens: [(p, [celulas_html])]; colunas: rótulos das células."""
    cab = "".join(f'<th class="valor">{esc(c)}</th>' for c in colunas)
    linhas = []
    for i, (p, celulas) in enumerate(itens, 1):
        selo = ('<span class="selo-casa selo-camara">Câmara</span>'
                if p["casa"] == "camara" else
                '<span class="selo-casa selo-senado">Senado</span>')
        linhas.append(f'<tr><td>{i}</td><td><a href="{prefixo}{esc(p["url"])}">'
                      f'{esc(p["nome"])}</a> {selo} <span class="meta">'
                      f'{esc(p["uf"])} · {esc(p.get("partido") or "")}</span></td>'
                      + "".join(f'<td class="valor">{c}</td>' for c in celulas)
                      + "</tr>")
    return ('<div class="rolagem"><table><thead><tr><th>#</th><th>Parlamentar</th>'
            + cab + "</tr></thead><tbody>" + "".join(linhas)
            + "</tbody></table></div>")


def pagina_voos(pessoas, medias, coletas):
    prefixo = "../"
    com = [p for p in pessoas if p["passagens"]["notas"]]
    com.sort(key=lambda p: -(p["passagens"]["total"] or 0))
    total_notas = sum(p["passagens"]["notas"] for p in com)
    total_valor = round(sum(p["passagens"]["total"] or 0 for p in com), 2)
    por_casa = {}
    for casa in ("camara", "senado"):
        lista = [p for p in com if p["casa"] == casa]
        por_casa[casa] = (len(lista), sum(p["passagens"]["notas"] for p in lista),
                          round(sum(p["passagens"]["total"] or 0 for p in lista), 2))
    sem_nota = [p for p in pessoas if p["total"] is not None and not p["passagens"]["notas"]]
    sem_cota = [p for p in pessoas if p["total"] is None]
    itens = [(p, [inteiro(p["passagens"]["notas"]), brl(p["passagens"]["total"]),
                  pct(p["passagens"]["total"], p["total"]), brl(p["media_casa"])])
             for p in com]
    corpo = (subnav(prefixo, "voos/")
             + "<h1>Voos e passagens na cota em 2026</h1>"
             + '<p class="nota">Passagens pagas pela cota parlamentar, nota a nota, '
               'nas duas Casas. Cobertura declarada: entra só a categoria de '
               'passagens da cota (CEAP na Câmara, CEAPS no Senado). Trajeto, '
               'companhia aérea e data do voo são <b>não verificado</b> — a fonte '
               'coletada traz a nota e o valor, sem o trecho voado. No Senado há '
               'também aquisição de passagens fora da cota, registrada na fonte '
               'e listada na camada de gastos extras de cada ficha; ela não entra '
               'nesta soma para não misturar rubricas.</p>'
             + '<div class="grade">'
             + cartao(brl(total_valor),
                      f'passagens na cota em 2026, em {inteiro(total_notas)} notas')
             + cartao(brl(por_casa["camara"][2]),
                      f'Câmara: {inteiro(por_casa["camara"][0])} deputados com nota '
                      f'de passagens, {inteiro(por_casa["camara"][1])} notas; média '
                      f'da cota da Casa {brl(medias["camara"]["media"])}')
             + cartao(brl(por_casa["senado"][2]),
                      f'Senado: {inteiro(por_casa["senado"][0])} senadores com nota '
                      f'de passagens, {inteiro(por_casa["senado"][1])} notas; média '
                      f'da cota da Casa {brl(medias["senado"]["media"])}')
             + cartao(inteiro(len(sem_nota)),
                      'parlamentares com cota coletada e nenhuma nota na categoria '
                      'de passagens — não prova ausência de viagem por outra rubrica')
             + "</div>"
             + "<h2>Ranking de passagens na cota</h2>"
             + '<p class="nota">Sempre com a média da cota da Casa ao lado. Valor '
               'alto em passagens é sinal de atenção para olhar as notas e a '
               'distância do estado até Brasília, não irregularidade.</p>'
             + tabela_parlamentares(itens, prefixo,
                                    ["Notas", "Total em passagens",
                                     "Fatia da cota", "Média da cota da Casa"])
             + (aviso_nv("parlamentares sem cota coletada",
                         ", ".join(f'{p["nome"]} ({p["uf"]})' for p in sem_cota)
                         + " — fora deste ranking até a coleta trazer a cota")
                if sem_cota else ""))
    return montar("Voos e passagens", corpo, rodape_padrao(coletas), prefixo)


def pagina_equipes(pessoas, coletas):
    prefixo = "../"
    senadores = []
    for p in pessoas:
        if p["casa"] != "senado":
            continue
        equipe = equipe_de(p)
        if equipe:
            senadores.append((p, equipe))
    senadores.sort(key=lambda pe: -(pe[1]["total"] or 0))
    sem_equipe_sen = [p for p in pessoas
                      if p["casa"] == "senado" and not equipe_de(p)]
    media_equipe = (round(sum(e["total"] for _, e in senadores) / len(senadores), 1)
                    if senadores else None)
    itens = []
    for p, e in senadores:
        itens.append((p, [
            inteiro(e["gabinete"]) if e.get("gabinete") is not None else "não verificado",
            inteiro(e["escritorio"]) if e.get("escritorio") is not None else "não verificado",
            inteiro(e["total"]) + ("*" if e.get("total_parcial") else ""),
            brl(e["custo"]) if e.get("custo") is not None else "não verificado"]))
    corpo = (subnav(prefixo, "equipes/")
             + "<h1>Equipes dos gabinetes</h1>"
             + '<p class="nota">Tamanho das equipes em contagem agregada, sem nome '
               'de servidor. Equipe grande é sinal de atenção para conferir a '
               'folha e a produção do gabinete, não irregularidade por si.</p>'
             + "<h2>Senado Federal</h2>"
             + f'<p class="nota">{inteiro(len(senadores))} senadores com pessoal '
               f'coletado; média de {str(media_equipe).replace(".", ",")} pessoas '
               f'por equipe conhecida (gabinete + escritório de apoio). '
               f'Custo da folha: <b>não verificado</b> — a folha de pagamento dos '
               f'gabinetes ainda não foi coletada nesta base, então nenhum custo '
               f'de equipe é estimado.</p>'
             + tabela_parlamentares(itens, prefixo,
                                    ["Gabinete", "Escritório", "Total conhecido",
                                     "Custo da folha"])
             + '<p class="nota">* Total conhecido soma só os campos informados '
               'pela fonte; campo ausente é "não verificado", nunca zero '
               'disfarçado.</p>'
             + (aviso_nv("senadores sem pessoal coletado",
                         ", ".join(f'{p["nome"]} ({p["uf"]})' for p in sem_equipe_sen))
                if sem_equipe_sen else "")
             + "<h2>Câmara dos Deputados</h2>"
             + aviso_nv("equipes dos deputados",
                        "a coleta do pessoal e da folha dos gabinetes da Câmara "
                        "ainda não entrou nesta base (coleta no Actions pendente). "
                        "A página está pronta: tamanho e custo entram quando a "
                        "fonte oficial for coletada, em contagem agregada e sem "
                        "nome de servidor. Até lá, nenhum número de equipe da "
                        "Câmara é estimado"))
    return montar("Equipes dos gabinetes", corpo, rodape_padrao(coletas), prefixo)


def pagina_panorama(pessoas, medias, coletas):
    prefixo = "../"
    total_geral = round(medias["camara"]["total_casa"] + medias["senado"]["total_casa"], 2)
    # média por partido (só quem tem cota coletada; n declarado)
    por_partido = defaultdict(list)
    for p in pessoas:
        if p["total"] is not None and p.get("partido"):
            por_partido[p["partido"]].append(p)
    partidos = sorted(
        ((nome, len(lista), round(sum(p["total"] for p in lista) / len(lista), 2),
          sum(1 for p in lista if p["casa"] == "camara"),
          sum(1 for p in lista if p["casa"] == "senado"))
         for nome, lista in por_partido.items()),
        key=lambda x: -x[2])
    linhas_partido = "".join(
        f'<tr><td>{esc(nome)}</td><td class="valor">{inteiro(n)}</td>'
        f'<td class="valor">{inteiro(ncam)} / {inteiro(nsen)}</td>'
        f'<td class="valor">{brl(media)}</td></tr>'
        for nome, n, media, ncam, nsen in partidos)
    # fornecedores que atendem mais gabinetes (CNPJ quando houver)
    forn = {}
    for p in pessoas:
        vistos = set()
        for n in p["notas"]:
            nome_f = fornecedor_publico(n.get("fornecedor"))
            cnpj = documento_publico(n.get("cnpj") or n.get("cnpjCpf"))
            chave = cnpj or norm(nome_f)
            reg = forn.setdefault(chave, {"nome": nome_f, "cnpj": cnpj,
                                          "gabinetes": set(), "valor": 0.0,
                                          "notas": 0})
            reg["valor"] += n.get("valor") or 0
            reg["notas"] += 1
            if chave not in vistos:
                reg["gabinetes"].add(p["url"])
                vistos.add(chave)
    top_forn = sorted(forn.values(),
                      key=lambda r: (-len(r["gabinetes"]), -r["valor"]))[:20]
    linhas_forn = "".join(
        f'<tr><td>{esc(r["nome"])}'
        + (f' <span class="meta">{esc(r["cnpj"])}</span>' if r["cnpj"] else "")
        + f'</td><td class="valor">{inteiro(len(r["gabinetes"]))}</td>'
          f'<td class="valor">{inteiro(r["notas"])}</td>'
          f'<td class="valor">{brl(round(r["valor"], 2))}</td></tr>'
        for r in top_forn)
    # emendas: resumo + top favorecidos, se o dado existir
    resumo = carregar_json(DADOS / "emendas" / "resumo.json")
    favorecidos = carregar_json(DADOS / "emendas" / "2026" / "favorecidos.json")
    if resumo:
        etapas = (resumo.get("etapas") or {}).get("geral") or {}
        bloco_emendas = ('<div class="grade">'
                         + cartao("não verificado",
                                  "indicado (dotação) das emendas de 2026 — o "
                                  "arquivo em massa da CGU não publica esse campo")
                         + cartao(brl(etapas.get("empenhado")), "empenhado em emendas de 2026")
                         + cartao(brl(etapas.get("liquidado")), "liquidado em emendas de 2026")
                         + cartao(brl(etapas.get("pago")), "pago em emendas de 2026")
                         + "</div>"
                         '<p class="nota">Etapas separadas, nunca somadas entre si. '
                         'Detalhe por autor em <a href="../emendas/">emendas</a> e '
                         'na ficha de cada parlamentar.</p>')
        if favorecidos and favorecidos.get("favorecidos"):
            top_fav = favorecidos["favorecidos"][:10]
            bloco_emendas += ("<h3>Quem mais recebeu pagamento de emendas em 2026</h3>"
                              '<p class="nota">Corte declarado: pagamentos feitos '
                              'em 2026, incluindo emendas de anos anteriores — não '
                              'somar com o pago das emendas do ano acima.</p>'
                              '<div class="rolagem"><table><thead><tr><th>Favorecido</th>'
                              '<th class="valor">Recebido em 2026</th>'
                              '<th class="valor">Pagamentos</th></tr></thead><tbody>'
                              + "".join(
                                  f'<tr><td>{esc(f.get("nome"))}'
                                  + (f' <span class="meta">{esc(documento_publico(f.get("cnpj")))}</span>'
                                     if documento_publico(f.get("cnpj")) else "")
                                  + f' <span class="meta">{esc(f.get("municipio") or "")}/'
                                    f'{esc(f.get("uf") or "")}</span></td>'
                                    f'<td class="valor">{brl(f.get("valorRecebidoNoAno"))}</td>'
                                    f'<td class="valor">{inteiro(f.get("pagamentos") or 0)}</td></tr>'
                                  for f in top_fav)
                              + "</tbody></table></div>")
    else:
        bloco_emendas = aviso_nv("emendas", "o resumo de emendas ainda não existe "
                                            "na base local")
    corpo = (subnav(prefixo, "panorama/")
             + "<h1>Panorama da cota em 2026</h1>"
             + '<p class="nota">O Congresso inteiro pela cota parlamentar: total, '
               'divisão entre as Casas, média por partido e os fornecedores que '
               'atendem mais gabinetes. Tudo soma de notas lidas uma a uma; '
               'divergência com o declarado pela fonte fica na ficha de cada '
               'parlamentar, sem ajuste aqui.</p>'
             + '<div class="grade">'
             + cartao(brl(total_geral),
                      f'cota de Câmara + Senado em 2026 '
                      f'({inteiro(medias["camara"]["notas"] + medias["senado"]["notas"])} notas)')
             + cartao(brl(medias["camara"]["total_casa"]),
                      f'Câmara: {inteiro(medias["camara"]["com_cota"])} deputados com '
                      f'cota coletada, média {brl(medias["camara"]["media"])} '
                      f'({pct(medias["camara"]["total_casa"], total_geral)} do total)')
             + cartao(brl(medias["senado"]["total_casa"]),
                      f'Senado: {inteiro(medias["senado"]["com_cota"])} senadores com '
                      f'cota coletada, média {brl(medias["senado"]["media"])} '
                      f'({pct(medias["senado"]["total_casa"], total_geral)} do total)')
             + "</div>"
             + "<h2>Média da cota por partido</h2>"
             + '<p class="nota">Média só de quem tem cota coletada, com o tamanho '
               'da bancada ao lado: partido pequeno oscila com um gabinete só. '
               'Média alta é sinal de atenção para olhar as fichas, não '
               'irregularidade do partido.</p>'
             + '<div class="rolagem"><table><thead><tr><th>Partido</th>'
               '<th class="valor">Com cota coletada</th>'
               '<th class="valor">Deputados / senadores</th>'
               '<th class="valor">Cota média em 2026</th></tr></thead><tbody>'
             + linhas_partido + "</tbody></table></div>"
             + "<h2>Fornecedores que atendem mais gabinetes</h2>"
             + '<p class="nota">Contagem de gabinetes distintos atendidos na cota '
               'das duas Casas, agrupando por CNPJ quando a nota traz o documento '
               '(CPF nunca é publicado nem usado como chave exibida). Fornecedor '
               'em muitos gabinetes é sinal de atenção para conferir contratos '
               'e preços — também pode ser serviço comum, como companhia aérea '
               'ou telefonia.</p>'
             + '<div class="rolagem"><table><thead><tr><th>Fornecedor</th>'
               '<th class="valor">Gabinetes</th><th class="valor">Notas</th>'
               '<th class="valor">Total recebido</th></tr></thead><tbody>'
             + linhas_forn + "</tbody></table></div>"
             + "<h2>Emendas em 2026</h2>" + bloco_emendas)
    return montar("Panorama da cota 2026", corpo, rodape_padrao(coletas), prefixo)


def pagina_bussola_gastos(pessoas, coletas):
    prefixo = "../"
    pontos, fora_eixo, sem_cota = [], 0, 0
    for p in pessoas:
        if not p["total"]:
            sem_cota += 1
            continue
        x = p["grupos"].get("Divulgação", 0.0) / p["total"] * 100
        y = p["grupos"].get("Locomoção e transporte", 0.0) / p["total"] * 100
        if not (0 <= x <= 100 and 0 <= y <= 100):
            fora_eixo += 1
        pontos.append((p, max(0.0, min(100.0, x)), max(0.0, min(100.0, y)), x, y))
    largura, altura, margem = 880, 560, 56
    def px(v):
        return margem + v / 100 * (largura - 2 * margem)
    def py(v):
        return altura - margem - v / 100 * (altura - 2 * margem)
    grade_svg = []
    for v in (0, 25, 50, 75, 100):
        grade_svg.append(
            f'<line x1="{px(v):.0f}" y1="{py(0):.0f}" x2="{px(v):.0f}" y2="{py(100):.0f}" '
            f'stroke="#232839"/><line x1="{px(0):.0f}" y1="{py(v):.0f}" '
            f'x2="{px(100):.0f}" y2="{py(v):.0f}" stroke="#232839"/>'
            f'<text x="{px(v):.0f}" y="{altura - margem + 20}" fill="#8b95aa" '
            f'font-size="12" text-anchor="middle">{v}%</text>'
            f'<text x="{margem - 10}" y="{py(v) + 4:.0f}" fill="#8b95aa" '
            f'font-size="12" text-anchor="end">{v}%</text>')
    circulos = []
    for p, x, y, x_real, y_real in pontos:
        cor = "#3987e5" if p["casa"] == "camara" else "#f5c842"
        circulos.append(
            f'<a href="../{esc(p["url"])}"><circle cx="{px(x):.1f}" cy="{py(y):.1f}" '
            f'r="4.5" fill="{cor}" fill-opacity="0.75" stroke="#070910">'
            f'<title>{esc(p["nome"])} ({esc(p["uf"])}) — divulgação '
            f'{x_real:.1f}% · locomoção {y_real:.1f}% · cota {brl(p["total"])}</title>'
            f'</circle></a>')
    svg = (f'<svg viewBox="0 0 {largura} {altura}" width="100%" role="img" '
           f'aria-label="Dispersão do mix de gastos da cota" '
           f'style="background:#0f1117;border:1px solid #232839;border-radius:12px">'
           + "".join(grade_svg) + "".join(circulos)
           + f'<text x="{largura / 2}" y="{altura - 12}" fill="#f0f3fa" '
             f'font-size="13" text-anchor="middle">% da cota em divulgação da '
             f'atividade parlamentar</text>'
           + f'<text x="16" y="{altura / 2}" fill="#f0f3fa" font-size="13" '
             f'text-anchor="middle" transform="rotate(-90 16 {altura / 2})">'
             f'% da cota em locomoção e transporte</text></svg>')
    corpo = (subnav(prefixo, "bussola-gastos/")
             + "<h1>Bússola de gastos</h1>"
             + '<p class="nota">Cada ponto é um parlamentar, posicionado pelo mix '
               'da própria cota em 2026: quanto vai para divulgação (eixo '
               'horizontal) e quanto vai para locomoção e transporte (eixo '
               'vertical). <span class="selo-casa selo-camara">Câmara</span> '
               '<span class="selo-casa selo-senado">Senado</span> '
               'Clique num ponto para abrir a ficha. Ponto longe do grupo é '
               'sinal de atenção para olhar as notas — perfil de gasto diferente '
               'pode ser legítimo, como mandato de estado distante ou de base '
               'no interior.</p>'
             + svg
             + "<h2>Metodologia declarada</h2>"
             + f'<p class="nota">Percentuais calculados sobre a soma das notas da '
               f'cota de cada parlamentar em 2026 ({inteiro(len(pontos))} '
               f'parlamentares com cota coletada; {inteiro(sem_cota)} sem cota '
               f'coletada ficam fora, como "não verificado"). Categorias das duas '
               f'Casas agrupadas por nós: divulgação reúne as categorias de '
               f'divulgação da atividade parlamentar; locomoção e transporte '
               f'reúne combustíveis, locação de veículos, táxi/pedágio e a '
               f'categoria de locomoção do Senado. Passagens ficam fora dos dois '
               f'eixos e estão em <a href="../voos/">voos e passagens</a>. '
               + (f'{inteiro(fora_eixo)} parlamentar(es) têm percentual fora da '
                  f'faixa de 0% a 100% por estorno em categoria e aparecem '
                  f'encostados na borda; o valor real está no título do ponto. '
                  if fora_eixo else "")
               + 'Nenhum eixo mede qualidade do mandato: é um mapa de perfil de '
                 'gasto, para escolher onde fiscalizar primeiro.</p>')
    return montar("Bússola de gastos", corpo, rodape_padrao(coletas), prefixo)


def pagina_bussola(coletas):
    prefixo = "../"
    corpo = (subnav(prefixo, "bussola/")
             + "<h1>Bússola de votações</h1>"
             + aviso_nv("votações nominais",
                        "a coleta das votações nominais da Câmara e do Senado "
                        "ainda não rodou nesta base (coleta no Actions pendente). "
                        "A funcionalidade está pronta — mapa de posicionamento a "
                        "partir dos votos registrados na fonte oficial, com "
                        "metodologia declarada — mas nenhum ponto é desenhado sem "
                        "o dado coletado: posicionamento político não é estimado, "
                        "inferido de discurso nem copiado de terceiros")
             + '<p class="nota">Enquanto isso, o perfil de gasto de cada '
               'parlamentar já está medido na '
               '<a href="../bussola-gastos/">bússola de gastos</a>, e presença e '
               'produção legislativa aparecem como "não verificado", com o '
               'motivo, na ficha de cada parlamentar.</p>'
             + '<div class="botoes"><a class="principal" href="../bussola-gastos/">'
               'Abrir a bússola de gastos</a><a href="../ranking/">Ranking da cota</a>'
               '<a href="../comparar/">Comparar parlamentares</a></div>')
    return montar("Bússola de votações", corpo, rodape_padrao(coletas), prefixo)


# ------------------------------------------------------------------- main
def gerar():
    pessoas, medias, coletas, referencias = carregar_pessoas()
    geradas = Counter()

    def gravar(caminho_rel, conteudo):
        destino = SITE / caminho_rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(conteudo, encoding="utf-8")
        geradas[caminho_rel.split("/")[0]] += 1

    for p in pessoas:
        pasta = SITE / p["pasta_url"] / p["slug"]
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "index.html").write_text(
            pagina_ficha(p, medias, coletas, referencias), encoding="utf-8")
        geradas["fichas"] += 1
        if p["notas"]:
            gravar_csv(pasta, p["notas"])
            geradas["csv"] += 1
            notas_dir = pasta / "notas"
            notas_dir.mkdir(exist_ok=True)
            (notas_dir / "index.html").write_text(
                pagina_notas(p, coletas), encoding="utf-8")
            geradas["notas"] += 1
    gravar("deputados/index.html", pagina_album(pessoas, "camara", medias, coletas))
    gravar("senadores/index.html", pagina_album(pessoas, "senado", medias, coletas))
    gravar("ranking/index.html", pagina_ranking(pessoas, medias, coletas))
    gravar("comparar/index.html", pagina_comparar(pessoas, coletas))
    gravar("voos/index.html", pagina_voos(pessoas, medias, coletas))
    gravar("equipes/index.html", pagina_equipes(pessoas, coletas))
    gravar("panorama/index.html", pagina_panorama(pessoas, medias, coletas))
    gravar("bussola-gastos/index.html", pagina_bussola_gastos(pessoas, coletas))
    gravar("bussola/index.html", pagina_bussola(coletas))
    indice = indice_publico(pessoas)
    (SITE / "parlamentares.json").write_text(
        json.dumps({"geradoEm": AGORA.isoformat(),
                    "total": len(indice), "parlamentares": indice},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    com_cota = sum(1 for p in pessoas if p["total"] is not None)
    print(f"experiência: {len(pessoas)} parlamentares ({com_cota} com cota, "
          f"{len(pessoas) - com_cota} não verificado) | fichas {geradas['fichas']} | "
          f"páginas de notas {geradas['notas']} | csv {geradas['csv']} | "
          f"álbuns 2 | ranking/comparar/voos/equipes/panorama/"
          f"bussola-gastos/bussola 7 | parlamentares.json {len(indice)} registros | "
          f"média Câmara {brl(medias['camara']['media'])} "
          f"({medias['camara']['com_cota']}) | média Senado "
          f"{brl(medias['senado']['media'])} ({medias['senado']['com_cota']})")
    return geradas


if __name__ == "__main__":
    gerar()
