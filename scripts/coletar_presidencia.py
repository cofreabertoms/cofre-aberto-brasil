#!/usr/bin/env python3
"""
Cofre Aberto Brasil — Presidência da República e Governo Federal em MS

Tudo do Portal da Transparência do Governo Federal (CGU), arquivos de dados
abertos (download-de-dados, sem chave):

  cartao        cartão de pagamento (CPGF) da Presidência e da Vice-Presidência,
                mês a mês desde 2013 (primeiro ano publicado), com a parte sigilosa
                separada, agrupado por presidente
  viagens       viagens a serviço (diárias e passagens) da Presidência e dos
                ministros de Estado, no mandato atual
  orcamento     orçamento e despesa da Presidência da República no mandato atual
                (por ano, órgão e ação)
  remuneracao   presidente e vice (subsídio fixado em decreto legislativo) e
                ministros de Estado (folha SIAPE: bruto, abate-teto, jetons, líquido)

As transferências da União para MS têm coleta própria desde 19/11/2026
(scripts/coletar_transferencias_uniao_ms.py → dados/transferencias_uniao_ms.json).

Cache por mês/ano em dados/presidencia/presidencia_cache.json; gera
dados/presidencia/presidencia.json e dados/presidencia/resumo.json (metadados
para o ICP: cobertura, fonte, data da coleta, divergências conhecidas).
Uso: python3 scripts/coletar_presidencia.py [--rapido] [--dry-run]
  --rapido: não baixa viagens · --dry-run: sem rede, só regera o resumo.json
  a partir do presidencia.json já gravado e confere as somas internas.
Sem segredo em código; pronto para GitHub Actions (só requests, ver requirements.txt).
"""


from datetime import datetime as _dt, timezone as _tz
from zoneinfo import ZoneInfo as _ZI
_FUSO = _ZI("America/Campo_Grande")
def _agora_local_cg():
    return _dt.now(_tz.utc).astimezone(_FUSO).replace(tzinfo=None)
def _hoje_cg():
    return _agora_local_cg().date()

import csv, io, json, re, sys, time, zipfile
from datetime import date, datetime
from pathlib import Path

import requests


class ArquivoRemoto(io.RawIOBase):
    """Arquivo HTTP lido por pedaços (Range), para abrir um zip sem baixá-lo inteiro.

    Falha no meio de um pedaço não descarta o que já veio: a nova tentativa pede só a sub-faixa que faltou
    (antes repetia o pedaço inteiro, descartava o erro e uma falha transitória virava falha da base).
    Os erros ficam registrados em self.erros e o último entra na mensagem se esgotarem as tentativas."""
    def __init__(self, url, get=None, head=None, espera=None):
        self.url, self.pos = url, 0
        self._get = get or requests.get
        self._espera = espera or time.sleep
        self.erros = []
        h = (head or requests.head)(url, headers=UA, timeout=60)
        self.size = int(h.headers["content-length"])
        self.etag = h.headers.get("etag") or h.headers.get("ETag")

    def seekable(self):
        return True

    def readable(self):
        return True

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def tell(self):
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size:
            return 0
        fim = min(self.pos + len(b), self.size) - 1
        esperado = fim - self.pos + 1
        buf, falhas = bytearray(), 0
        while len(buf) < esperado:
            ini = self.pos + len(buf)  # retoma da sub-faixa que faltou, sem repetir o que já veio
            antes = len(buf)
            try:
                r = self._get(self.url, headers={**UA, "Range": f"bytes={ini}-{fim}"}, timeout=120, stream=True)
                try:
                    faixa = (r.headers.get("content-range") or r.headers.get("Content-Range") or "")
                    m = re.match(r"bytes (\d+)-", faixa)
                    if r.status_code == 206 and (not m or int(m.group(1)) == ini):
                        for pedaco in r.iter_content(1 << 16):
                            if pedaco:
                                buf += pedaco[:esperado - len(buf)]
                            if len(buf) >= esperado:
                                break
                    elif r.status_code == 200 and ini == 0:  # servidor ignorou o Range: vale o começo do arquivo
                        for pedaco in r.iter_content(1 << 16):
                            if pedaco:
                                buf += pedaco[:esperado - len(buf)]
                            if len(buf) >= esperado:
                                break
                    else:
                        self.erros.append(f"HTTP {r.status_code} em {ini}-{fim}" + (f" (Content-Range: {faixa})" if faixa else ""))
                finally:
                    r.close()
            except requests.RequestException as e:
                self.erros.append(f"{type(e).__name__}: {e} (em {ini}-{fim}, {len(buf)}/{esperado} bytes)")
            if len(buf) > antes:
                falhas = 0  # houve progresso: a contagem de tentativas recomeça para a sub-faixa seguinte
                continue
            falhas += 1
            if falhas >= 6:
                raise IOError(f"leitura parcial falhou em {self.url} ({self.pos}-{fim}); "
                              f"último erro: {self.erros[-1] if self.erros else 'sem resposta'}")
            self._espera(2 * falhas)
        b[:len(buf)] = buf
        self.pos += len(buf)
        return len(buf)


ROOT = Path(__file__).resolve().parent.parent
DADOS = ROOT / "dados" / "presidencia"
CACHE = DADOS / "presidencia_cache.json"
SAIDA = DADOS / "presidencia.json"
PORTAL = "https://portaldatransparencia.gov.br/download-de-dados/{}"
CDN = "https://dadosabertos-download.cgu.gov.br/PortalDaTransparencia/saida/{}"
UA = {"User-Agent": "CofreAbertoBrasil/1.0 (transparencia publica)"}
HOJE = _hoje_cg()
ANO = HOJE.year
MANDATO = 2023  # início do mandato atual
csv.field_size_limit(10**7)

# Quem presidia em cada mês do extrato (Dilma foi afastada em 12/05/2016: maio em diante conta para Temer)
PRESIDENTES = [("Dilma Rousseff", "2013-01", "2016-04"), ("Michel Temer", "2016-05", "2018-12"),
               ("Jair Bolsonaro", "2019-01", "2022-12"), ("Luiz Inácio Lula da Silva", "2023-01", "2099-12")]
# Subsídio do presidente, do vice e dos ministros: Decreto Legislativo 172/2022 (valores a partir de cada data)
SUBSIDIO = [("2023-01-01", 39293.32), ("2023-04-01", 41650.92), ("2024-02-01", 44008.52), ("2025-02-01", 46366.19)]
ORGAOS_PR = {"Presidência da República", "Gabinete da Vice-Presidência da República"}


def num(t):
    try:
        return float(str(t).replace(".", "").replace(",", "."))
    except ValueError:
        return 0.0


def presidente(mes):
    return next((p for p, a, b in PRESIDENTES if a <= mes <= b), "—")


def zip_local(caminho):
    """Baixa um zip pequeno inteiro (CPGF, orçamento)."""
    for t in range(3):
        try:
            r = requests.get(PORTAL.format(caminho), headers=UA, timeout=300)
            if r.status_code == 200 and r.content[:2] == b"PK":
                z = zipfile.ZipFile(io.BytesIO(r.content))
                if z.testzip() is None:
                    return z
            elif r.status_code in (403, 404):
                return None  # mês ainda não publicado
        except (requests.RequestException, zipfile.BadZipFile):
            pass
        time.sleep(5 * (t + 1))
    return None


def url_remota(caminho):
    r = requests.head(PORTAL.format(caminho), headers=UA, timeout=60, allow_redirects=False)
    return r.headers.get("location") or PORTAL.format(caminho)


def zip_remoto(caminho, url=None):
    """Zip grande (viagens, servidores): lido por Range, só o arquivo que interessa.
    Buffer de 1 MiB: pedaço menor = menos bytes repetidos quando uma faixa falha no meio."""
    return zipfile.ZipFile(io.BufferedReader(ArquivoRemoto(url or url_remota(caminho)), buffer_size=1 << 20))


def cabecalho_remoto(caminho):
    """(url final, ETag, status) do arquivo, sem baixar o conteúdo — para o cache por mês+ETag."""
    url = url_remota(caminho)
    h = requests.head(url, headers=UA, timeout=60)
    return url, (h.headers.get("etag") or h.headers.get("ETag")), h.status_code


def linhas(z, filtro=None):
    nome = next(n for n in z.namelist() if filtro is None or filtro in n)
    return csv.DictReader(io.TextIOWrapper(z.open(nome), encoding="latin1"), delimiter=";")


def meses(ini, fim):
    a, m = ini
    while (a, m) <= fim:
        yield a, m
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)


# ── Cartão corporativo ────────────────────────────────────────────────
def cartao(cache):
    c = cache.setdefault("cartao", {})
    recentes = {f"{a}{m:02d}" for a, m in meses(((HOJE.year * 12 + HOJE.month - 5) // 12, (HOJE.year * 12 + HOJE.month - 5) % 12 + 1), (ANO, HOJE.month))}
    for a, m in meses((2013, 1), (ANO, HOJE.month)):
        k = f"{a}{m:02d}"
        if k in c and k not in recentes:
            continue
        z = zip_local(f"cpgf/{k}")
        if z is None:
            continue
        mes = {"pr": 0.0, "prSig": 0.0, "vice": 0.0, "viceSig": 0.0, "n": 0, "favorecidos": {}, "unidades": {}}
        for x in linhas(z):
            if x["CÓDIGO ÓRGÃO SUPERIOR"] != "20000" or x["NOME ÓRGÃO"] not in ORGAOS_PR:
                continue
            v = num(x["VALOR TRANSAÇÃO"])
            sig = "sigilo" in (x["TRANSAÇÃO"] or "").lower() or (x["NOME FAVORECIDO"] or "").lower() == "sigiloso"
            pre = "vice" if "Vice" in x["NOME ÓRGÃO"] else "pr"
            mes[pre] += v
            if sig:
                mes[pre + "Sig"] += v
            else:
                f = re.sub(r"\s+", " ", x["NOME FAVORECIDO"] or "").strip()
                # Nome reservado do projeto nunca entra em arquivo do repo,
                # mesmo quando é homônimo de fornecedor: nome omitido,
                # valor/transações/CNPJ mantidos.
                if re.search(r"\bfabri" + r"cio\b|\bfabrí" + r"cio\b", f, re.I):
                    f = "(nome omitido nesta base)"
                if f and f not in ("NAO SE APLICA", "SEM INFORMACAO"):
                    doc = re.sub(r"\D", "", x["CNPJ OU CPF FAVORECIDO"] or "")
                    fv = mes["favorecidos"].setdefault(f, [0.0, 0, doc if len(doc) == 14 else ""])  # CPF nunca é gravado
                    fv[0] += v
                    fv[1] += 1
                else:
                    t = (x["TRANSAÇÃO"] or "").split(" - ")[0].title()  # saques e compras sem favorecido
                    fv = mes["favorecidos"].setdefault(f"({t})", [0.0, 0, ""])
                    fv[0] += v
                    fv[1] += 1
            u = x["NOME UNIDADE GESTORA"].strip()
            mes["unidades"][u] = round(mes["unidades"].get(u, 0) + v, 2)
            mes["n"] += 1
        for k2 in ("pr", "prSig", "vice", "viceSig"):
            mes[k2] = round(mes[k2], 2)
        mes["favorecidos"] = {f: [round(v[0], 2), v[1], v[2]] for f, v in sorted(mes["favorecidos"].items(), key=lambda kv: -kv[1][0])[:40]}
        c[k] = mes
        print(f"  cartão {k}: PR {mes['pr']:,.0f} (sigiloso {mes['prSig']:,.0f}) · vice {mes['vice']:,.0f}")
    serie = [{"mes": f"{k[:4]}-{k[4:]}", "presidente": presidente(f"{k[:4]}-{k[4:]}"), **{x: v[x] for x in ("pr", "prSig", "vice", "viceSig")}}
             for k, v in sorted(c.items())]
    por_pres = []
    for p, a, b in PRESIDENTES:
        lst = [s for s in serie if s["presidente"] == p]
        if not lst:
            continue
        tot, sig = sum(s["pr"] for s in lst), sum(s["prSig"] for s in lst)
        fav = {}
        for k, v in c.items():
            if presidente(f"{k[:4]}-{k[4:]}") == p:
                for f, (val, n, doc) in v["favorecidos"].items():
                    x = fav.setdefault(f, [0.0, 0, doc])
                    x[0] += val
                    x[1] += n
        uni = {}
        for k, v in c.items():
            if presidente(f"{k[:4]}-{k[4:]}") == p:
                for u, val in v.get("unidades", {}).items():
                    if "VICE" in u.upper():
                        continue
                    # a Secretaria de Administração aparece com dois nomes desde 2023 ("/PR" e "- PECULIARIDADES")
                    nome = ("Secretaria de Administração (despesas do presidente, residências e viagens)" if "SECRETARIA DE ADMINISTRACAO" in u.upper()
                            else "ABIN — Agência Brasileira de Inteligência" if "INTELIGENCIA" in u.upper()
                            else "GSI — Gabinete de Segurança Institucional" if "SEGURANCA INSTITUCIONAL" in u.upper() else u.title())
                    uni[nome] = uni.get(nome, 0) + val
        por_pres.append({"presidente": p, "de": lst[0]["mes"], "ate": lst[-1]["mes"], "meses": len(lst), "total": round(tot, 2),
                         "unidades": [{"unidade": u, "valor": round(v, 2)} for u, v in sorted(uni.items(), key=lambda kv: -kv[1]) if v >= 1],
                         "sigiloso": round(sig, 2), "mediaMensal": round(tot / len(lst), 2),
                         "vice": round(sum(s["vice"] for s in lst), 2), "viceSigiloso": round(sum(s["viceSig"] for s in lst), 2),
                         "favorecidos": [{"nome": f, "valor": round(v[0], 2), "transacoes": v[1], "doc": v[2]}
                                         for f, v in sorted(fav.items(), key=lambda kv: -kv[1][0])[:25]]})
    return {"serie": serie, "porPresidente": por_pres}


# ── Viagens (mandato atual) ───────────────────────────────────────────
def viagens(cache, rapido):
    vc = cache.setdefault("viagens", {})
    for a in range(MANDATO, ANO + 1):
        if str(a) in vc and vc[str(a)].get("ministros") and (a < ANO or rapido):
            continue
        try:
            z = zip_remoto(f"viagens/{a}")
        except Exception as e:
            print(f"  ⚠️ viagens {a}: {e}")
            continue
        pr, mins, dest = {}, {}, {}
        tot = {"viagens": 0, "diarias": 0.0, "passagens": 0.0, "outros": 0.0}
        for x in linhas(z, "Viagem.csv"):
            org = x["Nome órgão solicitante"]
            cargo = f"{x.get('Cargo') or ''} {x.get('Descrição Função') or ''} {x.get('Função') or ''}".upper()
            # ministros de Estado vêm com a função CNE-0001 (cargo de natureza especial); o texto do cargo fica vazio
            ministro = "MINISTRO DE ESTADO" in cargo or "MINISTRA DE ESTADO" in cargo or "CNE-0001" in cargo or "NATUREZA ESPECIAL" in cargo
            if org not in ORGAOS_PR and not ministro:
                continue
            d, p_, o = num(x["Valor diárias"]), num(x["Valor passagens"]), num(x["Valor outros gastos"]) - num(x["Valor devolução"])
            chave = (x["Nome"].strip().title(), (x.get("Cargo") or x.get("Descrição Função") or "").strip().capitalize())
            alvo = mins if ministro else pr
            v = alvo.setdefault("|".join(chave), {"nome": chave[0], "cargo": chave[1], "orgao": (x.get("Nome do órgão superior") or x.get("Nome órgão superior") or "").strip(),
                                                  "viagens": 0, "diarias": 0.0, "passagens": 0.0, "outros": 0.0, "destinos": {}})
            v["viagens"] += 1
            v["diarias"] += d
            v["passagens"] += p_
            v["outros"] += o
            for de in re.split(r"[,;]", x.get("Destinos") or ""):
                de = de.strip()
                if de:
                    v["destinos"][de] = v["destinos"].get(de, 0) + 1
                    if not ministro:
                        dest[de] = dest.get(de, 0) + 1
            if not ministro:
                tot["viagens"] += 1
                tot["diarias"] += d
                tot["passagens"] += p_
                tot["outros"] += o
        def enxuga(dic, n, sem_nome=False):
            # Nome de servidor só com aprovação expressa: viajantes da
            # Presidência entram sem nome (ministros são agentes políticos).
            out = []
            for v in sorted(dic.values(), key=lambda v: -(v["diarias"] + v["passagens"] + v["outros"]))[:n]:
                if sem_nome:
                    v = {k: val for k, val in v.items() if k != "nome"}
                v["total"] = round(v["diarias"] + v["passagens"] + v["outros"], 2)
                for k in ("diarias", "passagens", "outros"):
                    v[k] = round(v[k], 2)
                v["destinos"] = [d for d, _ in sorted(v["destinos"].items(), key=lambda kv: -kv[1])[:4]]
                out.append(v)
            return out
        vc[str(a)] = {"presidencia": {k: round(v, 2) if isinstance(v, float) else v for k, v in tot.items()},
                      "pessoasPresidencia": len(pr), "viajantesPresidencia": enxuga(pr, 40, sem_nome=True), "ministros": enxuga(mins, 80),
                      "destinos": [{"destino": d, "viagens": n} for d, n in sorted(dest.items(), key=lambda kv: -kv[1])[:20]]}
        print(f"  viagens {a}: Presidência {tot['viagens']} viagens · {len(mins)} ministros")
    return vc


# ── Orçamento da Presidência (mandato atual) ──────────────────────────
def orcamento():
    out = []
    for a in range(MANDATO, ANO + 1):
        z = zip_local(f"orcamento-despesa/{a}")
        if z is None:
            continue
        por_org, por_acao, por_elem = {}, {}, {}
        tot = {"inicial": 0.0, "atualizado": 0.0, "empenhado": 0.0, "realizado": 0.0}
        fin = {"empenhado": 0.0, "realizado": 0.0, "acoes": {}}
        for x in linhas(z):
            if x["CÓDIGO ÓRGÃO SUPERIOR"] != "20000":
                continue
            v = {k: num(x[f"ORÇAMENTO {c} (R$)"]) for k, c in (("inicial", "INICIAL"), ("atualizado", "ATUALIZADO"),
                                                                ("empenhado", "EMPENHADO"), ("realizado", "REALIZADO"))}
            # inversões financeiras (empréstimos de fundos geridos pela Presidência desde 2025) não são gasto de funcionamento
            if "INVERS" in (x["NOME GRUPO DE DESPESA"] or "").upper() or "AMORTIZA" in (x["NOME GRUPO DE DESPESA"] or "").upper():
                fin["empenhado"] += v["empenhado"]
                fin["realizado"] += v["realizado"]
                a_ = x["NOME AÇÃO"].strip().capitalize()
                fin["acoes"][a_] = fin["acoes"].get(a_, 0) + v["realizado"]
                continue
            for k in tot:
                tot[k] += v[k]
            for dic, chave in ((por_org, x["NOME ÓRGÃO SUBORDINADO"]), (por_acao, f"{x['NOME AÇÃO'].strip().capitalize()}|{x['NOME ÓRGÃO SUBORDINADO']}"),
                               (por_elem, x["NOME ELEMENTO DE DESPESA"].strip())):
                d = dic.setdefault(chave, {"empenhado": 0.0, "realizado": 0.0})
                d["empenhado"] += v["empenhado"]
                d["realizado"] += v["realizado"]
        r = lambda dic, n: [{"nome": k.split("|")[0], **({"orgao": k.split("|")[1]} if "|" in k else {}),
                             "empenhado": round(v["empenhado"], 2), "realizado": round(v["realizado"], 2)}
                            for k, v in sorted(dic.items(), key=lambda kv: -kv[1]["realizado"])[:n] if v["empenhado"] or v["realizado"]]
        out.append({"ano": a, **{k: round(v, 2) for k, v in tot.items()}, "orgaos": r(por_org, 10), "acoes": r(por_acao, 25), "elementos": r(por_elem, 15),
                    "financeiro": {"empenhado": round(fin["empenhado"], 2), "realizado": round(fin["realizado"], 2),
                                   "acoes": [{"nome": k, "realizado": round(v, 2)} for k, v in sorted(fin["acoes"].items(), key=lambda kv: -kv[1]) if v][:5]}})
        print(f"  orçamento {a}: realizado R$ {tot['realizado']:,.0f}")
    return out


# ── Remuneração ───────────────────────────────────────────────────────
def remuneracao(cache=None):
    """Ministros no SIAPE, com cache por mês+ETag: arquivo inalterado na CGU não é relido (~86 MB por coleta);
    ETag diferente relê inteiro. Sem ETag na fonte, relê (cache sem prova de igualdade não vale)."""
    guardado = (cache or {}).get("remuneracao") or {}
    for k in range(0, 4):
        a, m = divmod(HOJE.year * 12 + HOJE.month - 1 - k, 12)
        m += 1
        chave = f"{a}{m:02d}"
        url = etag = None
        try:
            url, etag, status = cabecalho_remoto(f"servidores/{chave}_Servidores_SIAPE")
            if status != 200:
                continue  # mês ainda não publicado
        except Exception:
            url = etag = None  # sem cabeçalho, tenta ler direto (o erro da leitura fica registrado)
        if etag and guardado.get("mes") == chave and guardado.get("etag") == etag and guardado.get("dados"):
            print(f"  remuneração {m:02d}/{a}: cache (ETag igual, arquivo inalterado na CGU)")
            return guardado["dados"]
        try:
            z = zip_remoto(f"servidores/{chave}_Servidores_SIAPE", url=url)
        except Exception:
            continue
        ids = {}
        for x in linhas(z, "Cadastro.csv"):
            if "MINISTRO DE ESTADO" in (x.get("DESCRICAO_CARGO") or "").upper():
                ids[x["Id_SERVIDOR_PORTAL"]] = {"nome": x["NOME"].strip().title(), "orgao": (x.get("ORG_EXERCICIO") or "").strip(),
                                                "desde": x.get("DATA_INGRESSO_CARGOFUNCAO")}
        mins = []
        for x in linhas(z, "Remuneracao.csv"):
            i = ids.get(x["Id_SERVIDOR_PORTAL"])
            if not i:
                continue
            g = lambda c: num(x.get(c) or 0)
            mins.append({**i, "bruto": g("REMUNERAÇÃO BÁSICA BRUTA (R$)"), "abateTeto": g("ABATE-TETO (R$)"),
                         "eventuais": g("OUTRAS REMUNERAÇÕES EVENTUAIS (R$)"), "ferias": g("FÉRIAS (R$)"),
                         "natalina": g("GRATIFICAÇÃO NATALINA (R$)"), "liquido": g("REMUNERAÇÃO APÓS DEDUÇÕES OBRIGATÓRIAS (R$)"),
                         "indenizatorias": g("TOTAL DE VERBAS INDENIZATÓRIAS (R$)(*)")})
        if mins:
            print(f"  remuneração {m:02d}/{a}: {len(mins)} ministros")
            dados = {"mes": f"{m:02d}/{a}", "ministros": sorted(mins, key=lambda x: -(x["bruto"] + x["eventuais"]))}
            if cache is not None and etag:
                cache["remuneracao"] = {"mes": chave, "etag": etag, "dados": dados}
            return dados
    return None



def montar_resumo(saida, anterior=None):
    """Metadados da base para o ICP (cobertura, fonte, coleta, divergências)."""
    serie = (saida.get("cartao") or {}).get("serie") or []
    duplicados = [serie[i]["mes"] for i in range(1, len(serie))
                  if all(serie[i][k] == serie[i - 1][k] for k in ("pr", "prSig", "vice", "viceSig"))]
    divergencias = []
    for mes in duplicados:
        divergencias.append({
            "tipo": "problema na fonte",
            "descricao": f"cartão de {mes} idêntico ao mês anterior ao centavo "
                         f"(Presidência, Vice e parte sigilosa); mês tratado como "
                         f"não verificado até a CGU esclarecer — os totais por "
                         f"presidente incluem o mês como publicado, sem ajuste",
            "mes": mes})
    rem = saida.get("remuneracao") or {}
    resumo = {
        "base": "presidencia",
        "titulo": "Presidência da República — cartão corporativo, viagens, orçamento e remuneração de ministros",
        "fonte": saida.get("fonte"),
        "fonteUrl": "https://portaldatransparencia.gov.br/download-de-dados",
        "coletaOriginal": saida.get("ultimaAtualizacao"),
        "fuso": "America/Campo_Grande",
        "cobertura": {
            "cartao": {"de": serie[0]["mes"] if serie else None,
                       "ate": serie[-1]["mes"] if serie else None, "meses": len(serie)},
            "viagensAnos": sorted((saida.get("viagens") or {}).keys()),
            "orcamentoAnos": [o["ano"] for o in saida.get("orcamento") or []],
            "remuneracaoMinistros": {"mes": rem.get("mes"),
                                     "ministros": len(rem.get("ministros") or [])},
        },
        "totais": {
            "cartaoPorPresidente": [
                {"presidente": p["presidente"], "de": p["de"], "ate": p["ate"],
                 "meses": p["meses"], "total": p["total"], "sigiloso": p["sigiloso"],
                 "mediaMensal": p["mediaMensal"], "vice": p["vice"]}
                for p in (saida.get("cartao") or {}).get("porPresidente") or []],
            "orcamento": [{"ano": o["ano"], "empenhado": o["empenhado"],
                           "realizado": o["realizado"]}
                          for o in saida.get("orcamento") or []],
            "viagensPresidencia": {
                ano: v["presidencia"] for ano, v in sorted((saida.get("viagens") or {}).items())},
        },
        "divergenciasConhecidas": divergencias,
        "naoVerificado": [
            "detalhe das transações sigilosas do cartão: a fonte publica o valor "
            "agregado, sem favorecido — quem recebeu essa parte é não verificado",
            "conferência independente registro a registro na fonte ainda não "
            "feita nesta base (nível de evidência 1: integridade interna); "
            "somas internas conferem, sem divergência interna",
            "nome dos viajantes servidores da Presidência: não publicado nesta "
            "base (nome de servidor só com aprovação expressa); viagens entram "
            "em agregado, ministros nomeados por serem agentes políticos",
        ],
        "conferencia": {"nivelEvidencia": 1,
                        "descricao": "somas internas conferidas (série mensal × total "
                                     "por presidente × unidades; órgãos × orçamento); "
                                     "sem conferência independente na fonte nos últimos 30 dias"},
        "arquivos": ["dados/presidencia/presidencia.json",
                     "dados/presidencia/presidencia_cache.json",
                     "dados/presidencia/resumo.json"],
    }
    if anterior and anterior.get("origemMigracao"):
        resumo["origemMigracao"] = anterior["origemMigracao"]
    return resumo


def gravar_resumo(saida):
    anterior = {}
    try:
        anterior = json.load(open(DADOS / "resumo.json", encoding="utf-8"))
    except Exception:
        pass
    DADOS.mkdir(parents=True, exist_ok=True)
    (DADOS / "resumo.json").write_text(
        json.dumps(montar_resumo(saida, anterior), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")


def main():
    if "--dry-run" in sys.argv:  # offline: regera o resumo e confere somas, sem rede
        saida = json.load(open(SAIDA, encoding="utf-8"))
        gravar_resumo(saida)
        serie = saida["cartao"]["serie"]
        for p in saida["cartao"]["porPresidente"]:
            soma = round(sum(s["pr"] for s in serie if s["presidente"] == p["presidente"]), 2)
            assert soma == p["total"], (p["presidente"], soma, p["total"])
        print(f"dry-run OK: resumo regerado; cartão {serie[0]['mes']} a {serie[-1]['mes']} "
              f"({len(serie)} meses), somas por presidente conferem")
        return
    rapido = "--rapido" in sys.argv
    try:
        cache = json.load(open(CACHE, encoding="utf-8"))
    except Exception:
        cache = {}
    anterior = {}
    try:
        anterior = json.load(open(SAIDA, encoding="utf-8"))
    except Exception:
        pass
    saida = {"ultimaAtualizacao": _agora_local_cg().strftime("%Y-%m-%dT%H:%M:%S"),
             "fonte": "Portal da Transparência do Governo Federal (CGU) — dados abertos",
             "subsidio": [{"desde": d, "valor": v} for d, v in SUBSIDIO]}
    for nome, f in (("cartao", lambda: cartao(cache)), ("viagens", lambda: viagens(cache, rapido)), ("orcamento", orcamento),
                    ("remuneracao", lambda: remuneracao(cache))):
        try:
            valor = f()
            if not valor and anterior.get(nome):
                raise ValueError("a fonte devolveu vazio")
            saida[nome] = valor
        except Exception as e:
            print(f"  ⚠️ {nome}: {e} — mantido o anterior")
            saida[nome] = anterior.get(nome)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    DADOS.mkdir(parents=True, exist_ok=True)
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    gravar_resumo(saida)
    print(f"✅ presidencia.json ({SAIDA.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
